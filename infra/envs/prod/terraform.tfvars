# subscription_id is supplied by CI as TF_VAR_subscription_id
env                 = "prod"
prefix              = "mcpgw"
location            = "westeurope"
allow_app_tokens    = false
min_replicas        = 2
max_replicas        = 10
log_retention_days  = 90
enable_app_insights = true
enable_redis        = true # exact rate limits across replicas
