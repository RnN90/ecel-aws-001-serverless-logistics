provider "aws" {
  region              = local.profile.region
  allowed_account_ids = [var.account_id]
  default_tags {
    tags = local.tags
  }
}
