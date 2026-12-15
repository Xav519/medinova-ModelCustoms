# Isolated network for the model server (hard rules 10 and 11).
# - One private subnet in one AZ. No internet gateway, no NAT gateway, no
#   public IPs: the model can never reach the internet. The SCP and the
#   deployer policy also deny NAT/IGW/EIP creation (D-8), and a unit test
#   fails if any such resource appears in this code.
# - S3 through the free gateway endpoint, always on.
# - Interface endpoints (billed hourly) only while enable_test_network = true.

data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  az = coalesce(var.availability_zone, data.aws_availability_zones.available.names[0])
}

resource "aws_vpc" "this" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true # required by interface endpoint private DNS
  enable_dns_hostnames = true # required by interface endpoint private DNS
  tags                 = { Name = "${var.prefix}-vpc" }
}

# The default security group allows all egress. Strip every rule so nothing
# can use it by accident.
resource "aws_default_security_group" "this" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = "${var.prefix}-default-locked" }
}

resource "aws_subnet" "private" {
  vpc_id                  = aws_vpc.this.id
  cidr_block              = var.private_subnet_cidr
  availability_zone       = local.az
  map_public_ip_on_launch = false
  tags                    = { Name = "${var.prefix}-private-${local.az}" }
}

# Only the local VPC route plus the S3 gateway endpoint route. No 0.0.0.0/0.
resource "aws_route_table" "private" {
  vpc_id = aws_vpc.this.id
  tags   = { Name = "${var.prefix}-private" }
}

resource "aws_route_table_association" "private" {
  subnet_id      = aws_subnet.private.id
  route_table_id = aws_route_table.private.id
}

# --- S3 gateway endpoint (free) --------------------------------------------

data "aws_iam_policy_document" "s3_gateway" {
  # Endpoint policies need Principal "*": they cap what any caller in the VPC
  # can reach through the endpoint, while IAM still decides who may call.
  # Reads only, and only from project buckets and the bucket ECR uses to
  # serve image layers (documented by AWS for ECR over VPC endpoints).
  statement {
    sid     = "ReadProjectBucketsAndEcrLayers"
    effect  = "Allow"
    actions = ["s3:GetObject", "s3:ListBucket", "s3:GetBucketLocation"]
    resources = [
      "arn:aws:s3:::${var.prefix}-*",
      "arn:aws:s3:::${var.prefix}-*/*",
      "arn:aws:s3:::prod-${var.region}-starport-layer-bucket/*",
    ]
    principals {
      type        = "*"
      identifiers = ["*"]
    }
  }
}

resource "aws_vpc_endpoint" "s3" {
  vpc_id            = aws_vpc.this.id
  service_name      = "com.amazonaws.${var.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [aws_route_table.private.id]
  policy            = data.aws_iam_policy_document.s3_gateway.json
  tags              = { Name = "${var.prefix}-s3-gateway" }
}

data "aws_prefix_list" "s3" {
  prefix_list_id = aws_vpc_endpoint.s3.prefix_list_id
}

# --- Security groups (free) ------------------------------------------------

# The SageMaker endpoint (Phase 4). Egress only: HTTPS to the interface
# endpoints and to S3 through the gateway. No ingress: SageMaker invokes the
# container through its own control path, not through this group.
resource "aws_security_group" "model" {
  name        = "${var.prefix}-model"
  description = "SageMaker model endpoint: HTTPS egress to VPC endpoints only"
  vpc_id      = aws_vpc.this.id
  tags        = { Name = "${var.prefix}-model" }
}

resource "aws_vpc_security_group_egress_rule" "model_to_endpoints" {
  security_group_id            = aws_security_group.model.id
  description                  = "HTTPS to interface endpoints"
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
  referenced_security_group_id = aws_security_group.endpoints.id
}

resource "aws_vpc_security_group_egress_rule" "model_to_s3" {
  security_group_id = aws_security_group.model.id
  description       = "HTTPS to S3 through the gateway endpoint"
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
  prefix_list_id    = data.aws_prefix_list.s3.id
}

# The interface endpoints. Ingress HTTPS from the model group only, no egress.
resource "aws_security_group" "endpoints" {
  name        = "${var.prefix}-vpc-endpoints"
  description = "Interface endpoints: HTTPS from the model security group only"
  vpc_id      = aws_vpc.this.id
  tags        = { Name = "${var.prefix}-vpc-endpoints" }
}

resource "aws_vpc_security_group_ingress_rule" "endpoints_from_model" {
  security_group_id            = aws_security_group.endpoints.id
  description                  = "HTTPS from the model security group"
  ip_protocol                  = "tcp"
  from_port                    = 443
  to_port                      = 443
  referenced_security_group_id = aws_security_group.model.id
}

# --- Interface endpoints (billed hourly, test sessions only) ---------------

resource "aws_vpc_endpoint" "interface" {
  for_each = var.enable_test_network ? toset(var.interface_endpoint_services) : toset([])

  vpc_id              = aws_vpc.this.id
  service_name        = "com.amazonaws.${var.region}.${each.value}"
  vpc_endpoint_type   = "Interface"
  subnet_ids          = [aws_subnet.private.id] # single AZ (hard rule 11)
  security_group_ids  = [aws_security_group.endpoints.id]
  private_dns_enabled = true
  tags                = { Name = "${var.prefix}-${replace(each.value, ".", "-")}" }
}
