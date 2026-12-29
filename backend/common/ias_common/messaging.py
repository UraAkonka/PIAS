"""RabbitMQ publisher/consumer with confirms, manual ack and DLQ (ADR-004).

Routing layout:
  exchange        ias.events (topic, durable)
  queue           ias.<consumer>.<EventType>   bound with routing key <EventType>
  DLX             ias.dlx (direct, durable)
  DLQ             ias.<consumer>.<EventType>.dlq
Retries are bounded by the x-attempts header (max 5), then the message is
rejected without requeue and lands in the DLQ for manual review.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any, Awaitable, Callable

import aio_pika
from aio_pika import ExchangeType, Message
from aio_pika.abc import AbstractIncomingMessage

from .config import BaseServiceSettings

logger = logging.getLogger("ias.messaging")

ConsumerCallback = Callable[[dict[str, Any]], Awaitable[None]]

MAX_DELIVERY_ATTEMPTS = 5


def queue_name(consumer: str, routing_key: str) -> str:
    return f"ias.{consumer}.{routing_key}"


class Broker:
    """Owns the AMQP connection for one service process."""

    def __init__(self, settings: BaseServiceSettings):
        self.settings = settings
        self._connection: aio_pika.abc.AbstractRobustConnection | None = None
        self._channel: aio_pika.abc.AbstractChannel | None = None
        self._exchange: aio_pika.abc.AbstractExchange | None = None
        self._dlx: aio_pika.abc.AbstractExchange | None = None

    async def connect(self, declare: bool = True) -> None:
        self._connection = await aio_pika.connect_robust(self.settings.rabbitmq_url)
        self._channel = await self._connection.channel(publisher_confirms=True)
        self._exchange = await self._channel.declare_exchange(
            self.settings.rabbitmq_exchange, ExchangeType.TOPIC, durable=True
        )
        if declare:
            self._dlx = await self._channel.declare_exchange(
                self.settings.rabbitmq_dlx, ExchangeType.DIRECT, durable=True
            )

    @property
    def exchange(self):
        assert self._exchange is not None, "Broker is not connected"
        return self._exchange

    async def publish(self, routing_key: str, body: str, message_id: str | None = None) -> None:
        msg = Message(
            body=body.encode("utf-8"),
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            message_id=message_id or str(uuid.uuid4()),
        )
        # Publisher confirm: publish() returns after the broker confirmed the message.
        await self.exchange.publish(msg, routing_key=routing_key, mandatory=True)

    async def declare_queue(self, consumer: str, routing_key: str) -> aio_pika.abc.AbstractQueue:
        qname = queue_name(consumer, routing_key)
        q = await self._channel.declare_queue(
            qname,
            durable=True,
            arguments={
                "x-dead-letter-exchange": self.settings.rabbitmq_dlx,
                "x-dead-letter-routing-key": qname,
            },
        )
        await q.bind(self.exchange, routing_key=routing_key)
        dlq = await self._channel.declare_queue(qname + ".dlq", durable=True)
        await dlq.bind(self._dlx, routing_key=qname)
        return q

    async def consume(self, consumer: str, routing_keys: list[str], handler: ConsumerCallback) -> None:
        for rk in routing_keys:
            q = await self.declare_queue(consumer, rk)

            async def _callback(message: AbstractIncomingMessage, _consumer: str = consumer) -> None:
                await self._handle(message, _consumer, handler)

            await q.consume(_callback, no_ack=False)
            logger.info("consuming queue %s", queue_name(consumer, rk))

    async def _handle(self, message: AbstractIncomingMessage, consumer: str, handler: ConsumerCallback) -> None:
        try:
            payload = json.loads(message.body.decode("utf-8"))
            await handler(payload)
        except Exception as exc:  # noqa: BLE001
            attempts = int((message.headers or {}).get("x-attempts", 0)) + 1
            logger.warning("consumer=%s message failed (attempt %s): %s", consumer, attempts, exc)
            if attempts >= MAX_DELIVERY_ATTEMPTS:
                # Dead-letter: reject without requeue -> x-dead-letter-exchange routes to DLQ
                await message.reject(requeue=False)
                return
            try:
                await asyncio.sleep(min(2 ** (attempts - 1), 30) * 0.01)  # short backoff, real retry by republish
                await self.exchange.publish(
                    Message(
                        body=message.body,
                        content_type="application/json",
                        delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                        headers={**(message.headers or {}), "x-attempts": attempts},
                        message_id=message.message_id,
                    ),
                    routing_key=message.routing_key or "",
                )
                await message.ack()
            except Exception as re_exc:  # noqa: BLE001
                logger.error("republish failed: %s", re_exc)
                await message.reject(requeue=False)
            return
        try:
            await message.ack()
        except Exception:
            pass

    async def close(self) -> None:
        if self._connection is not None:
            await self._connection.close()
            self._connection = None
