# Frontend do LAB: arquivos públicos em bucket privado, servidos só pelo CloudFront.
locals {
  web_origin   = "https://${aws_cloudfront_distribution.web.domain_name}"
  api_base_url = trimsuffix(module.api.route_url, "/shipment-events")
  web_files    = setsubtract(fileset(var.web_path, "**"), ["index.html"])
  content_types = {
    css = "text/css; charset=utf-8"
    js  = "text/javascript; charset=utf-8"
    svg = "image/svg+xml"
  }
  cognito_domain = "${aws_cognito_user_pool_domain.web.domain}.auth.${local.profile.region}.amazoncognito.com"
  # config.json público do frontend, sem segredo. O Acceptance compara o arquivo servido com este valor.
  web_config = {
    lab_id   = local.profile.lab_id
    provider = "aws"
    api_url  = local.api_base_url
    auth = {
      region           = local.profile.region
      user_pool_id     = aws_cognito_user_pool.web.id
      client_id        = aws_cognito_user_pool_client.web.id
      identity_pool_id = aws_cognito_identity_pool.web.id
      domain           = local.cognito_domain
    }
  }
  # Fica no HTML, e não no header do CloudFront: a API libera no CORS o domínio da distribuição, e o header criaria um ciclo.
  web_connect_src = join(" ", [
    "connect-src 'self'",
    regex("^https://[^/]+", local.api_base_url),
    "https://${local.cognito_domain}",
    "https://cognito-idp.${local.profile.region}.amazonaws.com",
    "https://cognito-identity.${local.profile.region}.amazonaws.com",
  ])
}

# Exceção AWS-0132 (Phase 02.3), só neste bucket e até 28/12/2026: os arquivos são públicos por natureza, sem dado
# sensível. Compensam: SSE-S3 padrão, Block Public Access total e leitura só por esta distribuição (OAC).
#trivy:ignore:AWS-0132:exp:2026-12-28
resource "aws_s3_bucket" "web" {
  bucket        = "${local.prefix}-web-${var.account_id}"
  force_destroy = true
}
resource "aws_s3_bucket_public_access_block" "web" {
  bucket                  = aws_s3_bucket.web.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}
resource "aws_s3_bucket_policy" "web" {
  bucket = aws_s3_bucket.web.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "ReadFromThisDistribution"
      Effect    = "Allow"
      Principal = { Service = "cloudfront.amazonaws.com" }
      Action    = "s3:GetObject"
      Resource  = "${aws_s3_bucket.web.arn}/*"
      Condition = { StringEquals = { "aws:SourceArn" = aws_cloudfront_distribution.web.arn } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.web]
}
resource "aws_s3_object" "web" {
  for_each      = local.web_files
  bucket        = aws_s3_bucket.web.id
  key           = each.value
  source        = "${var.web_path}/${each.value}"
  source_hash   = filesha256("${var.web_path}/${each.value}")
  content_type  = local.content_types[reverse(split(".", each.value))[0]]
  cache_control = startswith(each.value, "assets/") ? "public, max-age=31536000, immutable" : "no-cache"
}
resource "aws_s3_object" "index" {
  bucket        = aws_s3_bucket.web.id
  key           = "index.html"
  content       = replace(file("${var.web_path}/index.html"), "connect-src 'self'", local.web_connect_src)
  content_type  = "text/html; charset=utf-8"
  cache_control = "no-cache"
}
resource "aws_s3_object" "config" {
  bucket        = aws_s3_bucket.web.id
  key           = "config.json"
  content_type  = "application/json"
  cache_control = "no-store"
  content       = jsonencode(local.web_config)
}

resource "aws_cloudfront_origin_access_control" "web" {
  name                              = "${local.prefix}-web"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}
resource "aws_cloudfront_response_headers_policy" "web" {
  name = "${local.prefix}-web"
  security_headers_config {
    content_security_policy {
      content_security_policy = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self' https:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
      override                = true
    }
    content_type_options {
      override = true
    }
    frame_options {
      frame_option = "DENY"
      override     = true
    }
    referrer_policy {
      referrer_policy = "no-referrer"
      override        = true
    }
    strict_transport_security {
      access_control_max_age_sec = 31536000
      override                   = true
    }
  }
}
# Exceção AWS-0011 (Phase 02.3), só nesta distribuição e até 28/12/2026: serve arquivos estáticos, sem API atrás dela.
# Compensam: só GET e HEAD, HTTPS, CSP, Shield Standard e o throttling e a autorização próprios da HTTP API.
#trivy:ignore:AWS-0011:exp:2026-12-28
resource "aws_cloudfront_distribution" "web" {
  enabled             = true
  comment             = "${local.prefix}-web"
  default_root_object = "index.html"
  http_version        = "http2and3"
  price_class         = "PriceClass_All"
  origin {
    domain_name              = aws_s3_bucket.web.bucket_regional_domain_name
    origin_id                = "web"
    origin_access_control_id = aws_cloudfront_origin_access_control.web.id
  }
  default_cache_behavior {
    target_origin_id           = "web"
    allowed_methods            = ["GET", "HEAD"]
    cached_methods             = ["GET", "HEAD"]
    viewer_protocol_policy     = "redirect-to-https"
    compress                   = true
    cache_policy_id            = "658327ea-f89d-4fab-a63d-7e88639e58f6" # Managed-CachingOptimized
    response_headers_policy_id = aws_cloudfront_response_headers_policy.web.id
  }
  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }
  viewer_certificate {
    cloudfront_default_certificate = true
  }
}
