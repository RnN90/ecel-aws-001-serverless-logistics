terraform {
  backend "s3" {
    region       = "us-east-1"
    key          = "labs/aws-001/lab/terraform.tfstate"
    encrypt      = true
    use_lockfile = true
  }
}
