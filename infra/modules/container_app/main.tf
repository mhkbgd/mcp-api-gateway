resource "azurerm_container_app" "this" {
  name                         = var.name
  resource_group_name          = var.resource_group_name
  container_app_environment_id = var.container_app_environment_id
  revision_mode                = "Single" # Multiple MAY be used later for blue/green
  workload_profile_name        = "Consumption"
  tags                         = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.identity_id]
  }

  registry {
    server   = var.registry_server
    identity = var.identity_id
  }

  ingress {
    external_enabled           = true
    target_port                = 8000
    transport                  = "auto"
    allow_insecure_connections = false

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }

    dynamic "ip_security_restriction" {
      for_each = var.allowed_ip_ranges
      content {
        name             = "allow-${ip_security_restriction.key}"
        action           = "Allow"
        ip_address_range = ip_security_restriction.value
      }
    }
  }

  template {
    min_replicas = var.min_replicas
    max_replicas = var.max_replicas

    http_scale_rule {
      name                = "http-concurrency"
      concurrent_requests = tostring(var.scale_concurrent_requests)
    }

    container {
      name   = "gateway"
      image  = var.image
      cpu    = var.cpu
      memory = var.memory

      dynamic "env" {
        for_each = var.env
        content {
          name  = env.key
          value = env.value
        }
      }

      liveness_probe {
        transport = "HTTP"
        path      = "/healthz"
        port      = 8000
      }
      readiness_probe {
        transport = "HTTP"
        path      = "/readyz"
        port      = 8000
      }
      startup_probe {
        transport               = "HTTP"
        path                    = "/readyz"
        port                    = 8000
        interval_seconds        = 5
        failure_count_threshold = 30
      }
    }
  }

  lifecycle {
    # Image rollouts are done by the deploy workflow (`az containerapp update`), not Terraform (spec D13).
    ignore_changes = [template[0].container[0].image]
  }
}

resource "azurerm_container_app_custom_domain" "this" {
  count            = var.custom_domain == null ? 0 : 1
  name             = var.custom_domain
  container_app_id = azurerm_container_app.this.id
  # A managed certificate is bound out of band (az containerapp hostname bind --validation-method CNAME);
  # Terraform must not fight over it.
  lifecycle {
    ignore_changes = [certificate_binding_type, container_app_environment_certificate_id]
  }
}
