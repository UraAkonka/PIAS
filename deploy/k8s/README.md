# Kubernetes profile: one-node учебный кластер (kind/minikube) — ADR-005.
#   kubectl apply -k deploy/k8s/base
#   kubectl -n ias-pc get pods,svc,ingress,pvc
# Проверки: готовность Pod, масштабирование stateless-сервиса до 3 реплик,
# удаление Pod (Deployment восстанавливает), rolling update, сохранность PVC.
#
# Замечание: образы собираются локально (docker build), в kind загружаются
# `kind load docker-image ias-orders:latest ...`; для minikube — `minikube image load`.
# Ingress требует установленного ingress-nginx controller (или включённого addon).
