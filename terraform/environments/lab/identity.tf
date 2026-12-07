# Usuários do frontend. O pool nasce vazio: o operador cria cada usuário depois do Deploy, fora do Terraform e do CI.
resource "aws_cognito_user_pool" "web" {
  name                = "${local.prefix}-web"
  user_pool_tier      = "LITE"
  deletion_protection = "INACTIVE"
  admin_create_user_config {
    allow_admin_create_user_only = true
  }
  account_recovery_setting {
    recovery_mechanism {
      name     = "admin_only"
      priority = 1
    }
  }
  username_configuration {
    case_sensitive = false
  }
  password_policy {
    minimum_length                   = 14
    require_lowercase                = true
    require_uppercase                = true
    require_numbers                  = true
    require_symbols                  = false
    temporary_password_validity_days = 1
  }
}
# O Cognito recusa "aws" no prefixo do domínio.
resource "aws_cognito_user_pool_domain" "web" {
  domain       = "ecel-lab001-${substr(sha256(var.account_id), 0, 10)}"
  user_pool_id = aws_cognito_user_pool.web.id
}
resource "aws_cognito_user_pool_client" "web" {
  name                                 = "${local.prefix}-web"
  user_pool_id                         = aws_cognito_user_pool.web.id
  generate_secret                      = false
  supported_identity_providers         = ["COGNITO"]
  allowed_oauth_flows_user_pool_client = true
  allowed_oauth_flows                  = ["code"]
  allowed_oauth_scopes                 = ["openid"]
  callback_urls                        = ["${local.web_origin}/"]
  logout_urls                          = ["${local.web_origin}/"]
  # Login só pela página do Cognito: a aplicação nunca recebe a senha.
  explicit_auth_flows           = ["ALLOW_REFRESH_TOKEN_AUTH"]
  prevent_user_existence_errors = "ENABLED"
  enable_token_revocation       = true
  access_token_validity         = 60
  id_token_validity             = 60
  refresh_token_validity        = 8
  token_validity_units {
    access_token  = "minutes"
    id_token      = "minutes"
    refresh_token = "hours"
  }
}
resource "aws_cognito_identity_pool" "web" {
  identity_pool_name               = "${local.prefix}-web"
  allow_unauthenticated_identities = false
  allow_classic_flow               = false
  cognito_identity_providers {
    client_id               = aws_cognito_user_pool_client.web.id
    provider_name           = aws_cognito_user_pool.web.endpoint
    server_side_token_check = true
  }
}
resource "aws_iam_role" "web_user" {
  name                 = "${local.prefix}-web-user"
  path                 = "/ecel/aws-001/"
  permissions_boundary = "arn:aws:iam::${var.account_id}:policy/ecel/ecel-aws-001-web-boundary"
  max_session_duration = 3600
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = "cognito-identity.amazonaws.com" }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals             = { "cognito-identity.amazonaws.com:aud" = aws_cognito_identity_pool.web.id }
        "ForAnyValue:StringLike" = { "cognito-identity.amazonaws.com:amr" = "authenticated" }
      }
    }]
  })
}
# Uma remessa e o histórico dela usam o mesmo padrão: no IAM, o curinga também casa com a barra. O Deny recusa
# caminhos mais profundos, como na identidade de exercício, e o Acceptance confere que só existem as quatro rotas.
resource "aws_iam_role_policy" "web_user" {
  name = "invoke-api"
  role = aws_iam_role.web_user.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = "execute-api:Invoke"
        Resource = [
          for route in ["POST/shipment-events", "GET/shipments", "GET/shipments/*"] : "${module.api.execution_arn}/lab/${route}"
        ]
      },
      {
        Effect   = "Deny"
        Action   = "execute-api:Invoke"
        Resource = "${module.api.execution_arn}/lab/GET/shipments/*/*/*"
      },
    ]
  })
}
resource "aws_cognito_identity_pool_roles_attachment" "web" {
  identity_pool_id = aws_cognito_identity_pool.web.id
  roles            = { authenticated = aws_iam_role.web_user.arn }
}
