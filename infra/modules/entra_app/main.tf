# Gateway app registration (spec 5.4 / 11.8): API with the `mcp.access` delegated scope, app roles,
# web redirect URI for the landing page and public-client redirect URIs for MCP clients.

resource "random_uuid" "scope_id" {}

resource "azuread_application" "this" {
  display_name                   = var.display_name
  owners                         = var.owners
  sign_in_audience               = "AzureADMyOrg"
  group_membership_claims        = var.emit_group_claims ? ["ApplicationGroup"] : null
  fallback_public_client_enabled = var.allow_public_client_flows

  api {
    requested_access_token_version = 2

    oauth2_permission_scope {
      id                         = random_uuid.scope_id.result
      value                      = "mcp.access"
      type                       = "User"
      enabled                    = true
      admin_consent_display_name = "Access the MCP gateway"
      admin_consent_description  = "Allows the app to call MCP gateway tools on behalf of the signed-in user."
      user_consent_display_name  = "Access the MCP gateway"
      user_consent_description   = "Allows the app to call MCP gateway tools on your behalf."
    }
  }

  dynamic "app_role" {
    for_each = var.app_roles
    content {
      id                   = app_role.value.id # stable UUIDs, never uuid()
      value                = app_role.key
      display_name         = app_role.key
      description          = app_role.value.description
      allowed_member_types = ["User", "Application"]
      enabled              = true
    }
  }

  web {
    redirect_uris = var.web_redirect_uris
    implicit_grant {
      access_token_issuance_enabled = false
      id_token_issuance_enabled     = false
    }
  }

  public_client {
    redirect_uris = var.public_client_redirect_uris
  }

  optional_claims {
    access_token {
      name = "upn"
    }
    id_token {
      name = "upn"
    }
    id_token {
      name = "email"
    }
  }

  lifecycle {
    ignore_changes = [identifier_uris] # managed by azuread_application_identifier_uri
  }
}

resource "azuread_application_identifier_uri" "this" {
  application_id = azuread_application.this.id
  identifier_uri = "api://${azuread_application.this.client_id}"
}

resource "azuread_service_principal" "this" {
  client_id                    = azuread_application.this.client_id
  app_role_assignment_required = true # only assigned users/groups can get a token at all
  owners                       = var.owners
}

resource "time_rotating" "landing_secret" {
  rotation_days = 90
}

resource "azuread_application_password" "landing" {
  application_id = azuread_application.this.id
  display_name   = "landing-page"
  rotate_when_changed = {
    rotation = time_rotating.landing_secret.id
  }
}

resource "azuread_application_pre_authorized" "clients" {
  for_each             = toset(var.preauthorized_client_ids)
  application_id       = azuread_application.this.id
  authorized_client_id = each.value
  permission_ids       = [random_uuid.scope_id.result]
}

resource "azuread_app_role_assignment" "this" {
  for_each            = var.role_assignments
  app_role_id         = azuread_application.this.app_role_ids[each.value.role]
  principal_object_id = each.value.principal_object_id
  resource_object_id  = azuread_service_principal.this.object_id
}
