# Container in the task definition. The ALB targets it by name, and it is
# MLflow's private DNS name.
CONTAINER_NAME = "mlflow"
# MLflow's default port, which the image keeps
MLFLOW_IMAGE_PORT = 5000
ARTIFACTS_PATH = "artifacts"
MLFLOW_FARGATE_CPU = 512
MLFLOW_FARGATE_MEMORY_MB = 2048

RDS_DB_NAME = "mlflowdb"
# Automated backups kept for stages that retain data
RDS_BACKUP_RETENTION_DAYS = 7
RDS_PORT = 5432
