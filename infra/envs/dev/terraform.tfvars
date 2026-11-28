# subscription_id is supplied by CI as TF_VAR_subscription_id
env                 = "dev"
prefix              = "mcpgw"
location            = "westeurope"
allow_app_tokens    = true # the nightly e2e test uses an app-only test principal
min_replicas        = 1
max_replicas        = 3
enable_app_insights = false
enable_redis        = false
