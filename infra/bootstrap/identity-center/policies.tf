# Policy documents for the ModelCustomsDeployer permission set and the
# ModelCustomsBoundary permissions boundary.
#
# Design:
# - Resource scoping by name prefix ("model-customs-*") wherever the service
#   supports resource-level permissions.
# - Every role the project creates must carry the permissions boundary, so the
#   deployer cannot escalate its own privileges by creating a stronger role.
# - Explicit Deny statements encode the project's hard rules (no NAT, no
#   internet gateway, only approved GPU instance types).
# - Wherever Resource = "*" is used, the comment above the statement says why.
#
# Expect a few AccessDenied errors on the first terraform apply: Terraform's
# AWS provider calls many read APIs, and some are only discovered at runtime.
# Missing actions are added here explicitly, never by widening to "service:*".

locals {
  acct = var.target_account_id
  r    = var.region
  p    = var.prefix

  # Log groups the project creates or reads. In IAM ARN matching, "*" also
  # matches ":", so "<group-prefix>-*" already covers the ":log-stream:..."
  # ARNs. Only the fixed-name TrainingJobs group needs an explicit ":*" entry.
  # (Keeping these lists tight matters: see the size limits noted per policy.)
  project_log_groups = [
    "arn:aws:logs:${local.r}:${local.acct}:log-group:/aws/lambda/${local.p}-*",
    "arn:aws:logs:${local.r}:${local.acct}:log-group:/aws/codebuild/${local.p}-*",
    "arn:aws:logs:${local.r}:${local.acct}:log-group:/aws/sagemaker/Endpoints/${local.p}-*",
    "arn:aws:logs:${local.r}:${local.acct}:log-group:/aws/sagemaker/TrainingJobs",
    "arn:aws:logs:${local.r}:${local.acct}:log-group:/aws/sagemaker/TrainingJobs:*",
    "arn:aws:logs:${local.r}:${local.acct}:log-group:/aws/vendedlogs/states/${local.p}-*",
    "arn:aws:logs:${local.r}:${local.acct}:log-group:/${local.p}/*",
  ]

  sagemaker_project_arns = [
    "arn:aws:sagemaker:${local.r}:${local.acct}:model/${local.p}-*",
    "arn:aws:sagemaker:${local.r}:${local.acct}:endpoint/${local.p}-*",
    "arn:aws:sagemaker:${local.r}:${local.acct}:endpoint-config/${local.p}-*",
    "arn:aws:sagemaker:${local.r}:${local.acct}:model-package-group/${local.p}-*",
    "arn:aws:sagemaker:${local.r}:${local.acct}:model-package/${local.p}-*",
    "arn:aws:sagemaker:${local.r}:${local.acct}:training-job/${local.p}-*",
  ]

  bedrock_arns = concat(
    [for id in var.bedrock_inference_profile_ids : "arn:aws:bedrock:${local.r}:${local.acct}:inference-profile/${id}"],
    # Cross-Region inference profiles route requests to several US Regions,
    # so the foundation-model ARN needs a Region wildcard.
    [for id in var.bedrock_judge_model_ids : "arn:aws:bedrock:*::foundation-model/${id}"],
  )
}

# ===========================================================================
# Deployer, part 1 of 3: permission set INLINE policy.
# Identity, IAM, KMS and every explicit Deny guardrail live here, in
# Identity Center, so nothing in the workload account can edit them.
# Limit: 10,240 non-whitespace characters (IAM Identity Center quota).
# ===========================================================================
data "aws_iam_policy_document" "deployer" {
  # Read-only discovery. Resource "*" because these List/Describe APIs do not
  # support resource-level permissions, and Terraform plus `make cost-check`
  # must see existing resources. Secrets, SSM and S3 object reads are NOT here.
  statement {
    sid    = "ReadOnlyDiscovery"
    effect = "Allow"
    actions = [
      "sts:GetCallerIdentity",
      "ec2:DescribeAvailabilityZones",
      "ec2:DescribeVpcs",
      "ec2:DescribeVpcAttribute",
      "ec2:DescribeSubnets",
      "ec2:DescribeRouteTables",
      "ec2:DescribeSecurityGroups",
      "ec2:DescribeSecurityGroupRules",
      "ec2:DescribeVpcEndpoints",
      "ec2:DescribeVpcEndpointServices",
      "ec2:DescribePrefixLists",
      "ec2:DescribeNetworkInterfaces",
      "ec2:DescribeNatGateways",
      "ec2:DescribeInternetGateways",
      "ec2:DescribeNetworkAcls",
      "ec2:DescribeFlowLogs",
      "ec2:DescribeTags",
      "ec2:DescribeAddresses",
      "sagemaker:ListEndpoints",
      "sagemaker:ListEndpointConfigs",
      "sagemaker:ListModels",
      "sagemaker:ListTrainingJobs",
      "sagemaker:ListModelPackageGroups",
      "sagemaker:ListModelPackages",
      "sagemaker:Search",
      "iam:ListRoles",
      "iam:ListPolicies",
      "kms:ListKeys",
      "kms:ListAliases",
      "logs:DescribeLogGroups",
      "ecr:DescribeRepositories",
      "ecr:GetRegistryScanningConfiguration",
      "lambda:ListFunctions",
      "states:ListStateMachines",
      "states:ValidateStateMachineDefinition",
      "events:ListRules",
      "codebuild:ListProjects",
      "codebuild:ListBuilds",
      "securityhub:DescribeHub",
      "securityhub:GetEnabledStandards",
      "inspector2:BatchGetAccountStatus",
      "inspector2:ListFindings",
      "inspector2:ListCoverage",
      "cloudtrail:DescribeTrails",
      "cloudtrail:ListTrails",
      "servicequotas:GetServiceQuota",
      "servicequotas:GetAWSDefaultServiceQuota",
      "servicequotas:ListServiceQuotas",
      "servicequotas:ListRequestedServiceQuotaChangeHistoryByQuota",
      "bedrock:ListFoundationModels",
      "bedrock:GetFoundationModel",
      "bedrock:ListInferenceProfiles",
      "bedrock:GetInferenceProfile",
      "pricing:GetProducts",
      "tag:GetResources",
      "s3:ListAllMyBuckets",
    ]
    resources = ["*"]
  }

  # KMS key creation. The key ARN is unknown before creation, so Resource
  # must be "*"; restricted by requiring the Project tag at creation.
  statement {
    sid       = "KmsCreateTaggedKey"
    effect    = "Allow"
    actions   = ["kms:CreateKey", "kms:TagResource"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "aws:RequestTag/Project"
      values   = [local.p]
    }
  }

  statement {
    sid    = "KmsManageProjectKeys"
    effect = "Allow"
    actions = [
      "kms:DescribeKey",
      "kms:GetKeyPolicy",
      "kms:PutKeyPolicy",
      "kms:GetKeyRotationStatus",
      "kms:EnableKeyRotation",
      "kms:ListResourceTags",
      "kms:TagResource",
      "kms:UntagResource",
      "kms:UpdateKeyDescription",
      "kms:ScheduleKeyDeletion",
      "kms:CancelKeyDeletion",
      "kms:CreateAlias",
      "kms:DeleteAlias",
      "kms:UpdateAlias",
      "kms:Encrypt",
      "kms:Decrypt",
      "kms:ReEncryptFrom",
      "kms:ReEncryptTo",
      "kms:GenerateDataKey",
      "kms:GenerateDataKeyWithoutPlaintext",
    ]
    resources = ["arn:aws:kms:${local.r}:${local.acct}:key/*"]
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/Project"
      values   = [local.p]
    }
  }

  statement {
    sid       = "KmsManageProjectAliases"
    effect    = "Allow"
    actions   = ["kms:CreateAlias", "kms:DeleteAlias", "kms:UpdateAlias"]
    resources = ["arn:aws:kms:${local.r}:${local.acct}:alias/${local.p}*"]
  }

  # IAM: roles can only be created WITH the project permissions boundary.
  statement {
    sid    = "IamCreateRolesOnlyWithBoundary"
    effect = "Allow"
    actions = [
      "iam:CreateRole",
      "iam:PutRolePermissionsBoundary",
      "iam:PutRolePolicy",
      "iam:DeleteRolePolicy",
      "iam:AttachRolePolicy",
      "iam:DetachRolePolicy",
    ]
    resources = ["arn:aws:iam::${local.acct}:role/${local.p}-*"]
    condition {
      test     = "StringEquals"
      variable = "iam:PermissionsBoundary"
      values   = [local.boundary_policy_arn]
    }
  }

  statement {
    sid    = "IamManageProjectRoles"
    effect = "Allow"
    actions = [
      "iam:GetRole",
      "iam:DeleteRole",
      "iam:UpdateRole",
      "iam:UpdateRoleDescription",
      "iam:UpdateAssumeRolePolicy",
      "iam:TagRole",
      "iam:UntagRole",
      "iam:GetRolePolicy",
      "iam:ListRolePolicies",
      "iam:ListAttachedRolePolicies",
      "iam:ListInstanceProfilesForRole",
      "iam:ListRoleTags",
    ]
    resources = ["arn:aws:iam::${local.acct}:role/${local.p}-*"]
  }

  statement {
    sid    = "IamManageProjectPolicies"
    effect = "Allow"
    actions = [
      "iam:CreatePolicy",
      "iam:DeletePolicy",
      "iam:CreatePolicyVersion",
      "iam:DeletePolicyVersion",
      "iam:SetDefaultPolicyVersion",
      "iam:GetPolicy",
      "iam:GetPolicyVersion",
      "iam:ListPolicyVersions",
      "iam:ListEntitiesForPolicy",
      "iam:TagPolicy",
      "iam:UntagPolicy",
    ]
    resources = ["arn:aws:iam::${local.acct}:policy/${local.p}-*"]
  }

  statement {
    sid       = "IamReadBoundary"
    effect    = "Allow"
    actions   = ["iam:GetPolicy", "iam:GetPolicyVersion"]
    resources = [local.boundary_policy_arn]
  }

  statement {
    sid       = "IamPassProjectRolesToProjectServices"
    effect    = "Allow"
    actions   = ["iam:PassRole"]
    resources = ["arn:aws:iam::${local.acct}:role/${local.p}-*"]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values = [
        "sagemaker.amazonaws.com",
        "lambda.amazonaws.com",
        "states.amazonaws.com",
        "codebuild.amazonaws.com",
        "events.amazonaws.com",
        "vpc-flow-logs.amazonaws.com",
      ]
    }
  }

  # Service-linked roles for Inspector and Security Hub, created on enable.
  statement {
    sid       = "IamServiceLinkedRoles"
    effect    = "Allow"
    actions   = ["iam:CreateServiceLinkedRole"]
    resources = ["arn:aws:iam::${local.acct}:role/aws-service-role/*"]
    condition {
      test     = "StringEquals"
      variable = "iam:AWSServiceName"
      values = [
        "inspector2.amazonaws.com",
        "securityhub.amazonaws.com",
      ]
    }
  }

  # ---------------- Guardrails (explicit Deny always wins) ----------------

  # Hard rule 10: never a NAT gateway or any internet path. Also blocks
  # Elastic IPs (billed when idle).
  statement {
    sid    = "DenyInternetPaths"
    effect = "Deny"
    actions = [
      "ec2:CreateNatGateway",
      "ec2:CreateInternetGateway",
      "ec2:AttachInternetGateway",
      "ec2:CreateEgressOnlyInternetGateway",
      "ec2:AllocateAddress",
    ]
    resources = ["*"]
  }

  # Cost guardrail: only approved instance types for endpoints and training.
  statement {
    sid       = "DenyUnapprovedSageMakerInstanceTypes"
    effect    = "Deny"
    actions   = ["sagemaker:CreateEndpointConfig", "sagemaker:CreateTrainingJob"]
    resources = ["*"]
    condition {
      test     = "ForAnyValue:StringNotEquals"
      variable = "sagemaker:InstanceTypes"
      values   = var.allowed_sagemaker_instance_types
    }
  }

  # Requests without an instance type (e.g. serverless) are also denied, so
  # the rule above cannot be bypassed by omission.
  statement {
    sid       = "DenySageMakerWithoutInstanceType"
    effect    = "Deny"
    actions   = ["sagemaker:CreateEndpointConfig", "sagemaker:CreateTrainingJob"]
    resources = ["*"]
    condition {
      test     = "Null"
      variable = "sagemaker:InstanceTypes"
      values   = ["true"]
    }
  }

  # The deployer can never weaken or remove the permissions boundary, nor
  # edit its own customer managed policies (parts 2 and 3 below). Their names
  # are outside the "model-customs-*" prefix anyway; this Deny is the backstop.
  statement {
    sid    = "DenyBoundaryTampering"
    effect = "Deny"
    actions = [
      "iam:CreatePolicyVersion",
      "iam:DeletePolicy",
      "iam:DeletePolicyVersion",
      "iam:SetDefaultPolicyVersion",
    ]
    resources = concat([local.boundary_policy_arn], local.deployer_managed_policy_arns)
  }

  statement {
    sid       = "DenyBoundaryRemoval"
    effect    = "Deny"
    actions   = ["iam:DeleteRolePermissionsBoundary"]
    resources = ["*"]
  }
}

# ===========================================================================
# Deployer, part 2 of 3: customer managed policy ModelCustomsDeployerPlatform
# (network, storage, containers, compute, orchestration).
# Limit: 6,144 non-whitespace characters per managed policy.
# ===========================================================================
data "aws_iam_policy_document" "deployer_platform" {
  # Networking. EC2 create APIs have inconsistent tag-on-create support, so
  # tag conditions break Terraform. Scoped to this account and Region instead,
  # with internet paths blocked by the DenyInternetPaths statement below.
  statement {
    sid    = "Ec2NetworkManage"
    effect = "Allow"
    actions = [
      "ec2:CreateVpc",
      "ec2:DeleteVpc",
      "ec2:ModifyVpcAttribute",
      "ec2:CreateSubnet",
      "ec2:DeleteSubnet",
      "ec2:ModifySubnetAttribute",
      "ec2:CreateRouteTable",
      "ec2:DeleteRouteTable",
      "ec2:AssociateRouteTable",
      "ec2:DisassociateRouteTable",
      "ec2:CreateRoute",
      "ec2:DeleteRoute",
      "ec2:CreateSecurityGroup",
      "ec2:DeleteSecurityGroup",
      "ec2:AuthorizeSecurityGroupIngress",
      "ec2:AuthorizeSecurityGroupEgress",
      "ec2:RevokeSecurityGroupIngress",
      "ec2:RevokeSecurityGroupEgress",
      "ec2:ModifySecurityGroupRules",
      "ec2:CreateVpcEndpoint",
      "ec2:ModifyVpcEndpoint",
      "ec2:DeleteVpcEndpoints",
      "ec2:CreateFlowLogs",
      "ec2:DeleteFlowLogs",
      "ec2:DeleteNetworkInterface",
      "ec2:CreateTags",
      "ec2:DeleteTags",
    ]
    resources = ["arn:aws:ec2:${local.r}:${local.acct}:*"]
  }

  # S3 buckets of the project only. GetBucket*/PutBucket* wildcards: the
  # Terraform S3 resource reads and writes more than a dozen bucket
  # sub-configurations; the scope is still limited to project buckets.
  statement {
    sid    = "S3ProjectBuckets"
    effect = "Allow"
    actions = [
      "s3:CreateBucket",
      "s3:DeleteBucket",
      "s3:ListBucket",
      "s3:ListBucketVersions",
      "s3:GetBucket*",
      "s3:PutBucket*",
      "s3:DeleteBucketPolicy",
      "s3:GetAccelerateConfiguration",
      "s3:GetLifecycleConfiguration",
      "s3:PutLifecycleConfiguration",
      "s3:GetReplicationConfiguration",
      "s3:GetEncryptionConfiguration",
      "s3:PutEncryptionConfiguration",
    ]
    resources = ["arn:aws:s3:::${local.p}-*"]
  }

  statement {
    sid    = "S3ProjectObjects"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:GetObjectVersion",
      "s3:GetObjectTagging",
      "s3:PutObject",
      "s3:PutObjectTagging",
      "s3:DeleteObject",
      "s3:DeleteObjectVersion",
      "s3:AbortMultipartUpload",
      "s3:ListMultipartUploadParts",
    ]
    resources = ["arn:aws:s3:::${local.p}-*/*"]
  }

  statement {
    sid    = "EcrProjectRepositories"
    effect = "Allow"
    actions = [
      "ecr:CreateRepository",
      "ecr:DeleteRepository",
      "ecr:DescribeImages",
      "ecr:ListImages",
      "ecr:BatchDeleteImage",
      "ecr:BatchGetImage",
      "ecr:GetDownloadUrlForLayer",
      "ecr:BatchCheckLayerAvailability",
      "ecr:InitiateLayerUpload",
      "ecr:UploadLayerPart",
      "ecr:CompleteLayerUpload",
      "ecr:PutImage",
      "ecr:PutLifecyclePolicy",
      "ecr:GetLifecyclePolicy",
      "ecr:DeleteLifecyclePolicy",
      "ecr:PutImageScanningConfiguration",
      "ecr:PutImageTagMutability",
      "ecr:SetRepositoryPolicy",
      "ecr:GetRepositoryPolicy",
      "ecr:DeleteRepositoryPolicy",
      "ecr:DescribeImageScanFindings",
      "ecr:TagResource",
      "ecr:UntagResource",
      "ecr:ListTagsForResource",
    ]
    resources = ["arn:aws:ecr:${local.r}:${local.acct}:repository/${local.p}-*"]
  }

  # Registry-wide and account-wide settings have no resource ARN.
  # GetAuthorizationToken is account-level by design.
  statement {
    sid    = "EcrInspectorAccountLevel"
    effect = "Allow"
    actions = [
      "ecr:GetAuthorizationToken",
      "ecr:PutRegistryScanningConfiguration",
      "inspector2:Enable",
      "inspector2:Disable",
    ]
    resources = ["*"]
  }

  statement {
    sid    = "LambdaProjectFunctions"
    effect = "Allow"
    actions = [
      "lambda:CreateFunction",
      "lambda:DeleteFunction",
      "lambda:GetFunction",
      "lambda:GetFunctionConfiguration",
      "lambda:GetFunctionCodeSigningConfig",
      "lambda:GetPolicy",
      "lambda:ListVersionsByFunction",
      "lambda:UpdateFunctionCode",
      "lambda:UpdateFunctionConfiguration",
      "lambda:PublishVersion",
      "lambda:AddPermission",
      "lambda:RemovePermission",
      "lambda:CreateFunctionUrlConfig",
      "lambda:GetFunctionUrlConfig",
      "lambda:UpdateFunctionUrlConfig",
      "lambda:DeleteFunctionUrlConfig",
      "lambda:PutFunctionConcurrency",
      "lambda:DeleteFunctionConcurrency",
      "lambda:InvokeFunction",
      "lambda:InvokeFunctionUrl",
      "lambda:TagResource",
      "lambda:UntagResource",
      "lambda:ListTags",
    ]
    resources = ["arn:aws:lambda:${local.r}:${local.acct}:function:${local.p}-*"]
  }

  statement {
    sid    = "StepFunctionsProject"
    effect = "Allow"
    actions = [
      "states:CreateStateMachine",
      "states:UpdateStateMachine",
      "states:DeleteStateMachine",
      "states:DescribeStateMachine",
      "states:ListStateMachineVersions",
      "states:StartExecution",
      "states:StopExecution",
      "states:DescribeExecution",
      "states:GetExecutionHistory",
      "states:ListExecutions",
      "states:TagResource",
      "states:UntagResource",
      "states:ListTagsForResource",
    ]
    resources = [
      "arn:aws:states:${local.r}:${local.acct}:stateMachine:${local.p}-*",
      "arn:aws:states:${local.r}:${local.acct}:execution:${local.p}-*:*",
    ]
  }

  statement {
    sid    = "EventBridgeProjectRules"
    effect = "Allow"
    actions = [
      "events:PutRule",
      "events:DeleteRule",
      "events:DescribeRule",
      "events:EnableRule",
      "events:DisableRule",
      "events:PutTargets",
      "events:RemoveTargets",
      "events:ListTargetsByRule",
      "events:TagResource",
      "events:UntagResource",
      "events:ListTagsForResource",
    ]
    resources = ["arn:aws:events:${local.r}:${local.acct}:rule/${local.p}-*"]
  }

  statement {
    sid    = "CodeBuildProject"
    effect = "Allow"
    actions = [
      "codebuild:CreateProject",
      "codebuild:UpdateProject",
      "codebuild:DeleteProject",
      "codebuild:BatchGetProjects",
      "codebuild:StartBuild",
      "codebuild:StopBuild",
      "codebuild:RetryBuild",
      "codebuild:BatchGetBuilds",
      "codebuild:ListBuildsForProject",
    ]
    resources = ["arn:aws:codebuild:${local.r}:${local.acct}:project/${local.p}-*"]
  }
}

# ===========================================================================
# Deployer, part 3 of 3: customer managed policy ModelCustomsDeployerMlops
# (SageMaker, logs, findings, audit, secrets, budgets, Bedrock).
# Limit: 6,144 non-whitespace characters per managed policy.
# ===========================================================================
data "aws_iam_policy_document" "deployer_mlops" {
  statement {
    sid    = "LogsProjectGroups"
    effect = "Allow"
    actions = [
      "logs:CreateLogGroup",
      "logs:DeleteLogGroup",
      "logs:PutRetentionPolicy",
      "logs:DeleteRetentionPolicy",
      "logs:AssociateKmsKey",
      "logs:DisassociateKmsKey",
      "logs:TagResource",
      "logs:UntagResource",
      "logs:ListTagsForResource",
      "logs:TagLogGroup",
      "logs:ListTagsLogGroup",
      "logs:DescribeLogStreams",
      "logs:GetLogEvents",
      "logs:FilterLogEvents",
    ]
    resources = local.project_log_groups
  }

  statement {
    sid    = "SageMakerProjectResources"
    effect = "Allow"
    actions = [
      "sagemaker:CreateModel",
      "sagemaker:DeleteModel",
      "sagemaker:DescribeModel",
      "sagemaker:CreateEndpointConfig",
      "sagemaker:DeleteEndpointConfig",
      "sagemaker:DescribeEndpointConfig",
      "sagemaker:CreateEndpoint",
      "sagemaker:UpdateEndpoint",
      "sagemaker:DeleteEndpoint",
      "sagemaker:DescribeEndpoint",
      "sagemaker:InvokeEndpoint",
      "sagemaker:CreateModelPackageGroup",
      "sagemaker:DeleteModelPackageGroup",
      "sagemaker:DescribeModelPackageGroup",
      "sagemaker:CreateModelPackage",
      "sagemaker:UpdateModelPackage",
      "sagemaker:DeleteModelPackage",
      "sagemaker:DescribeModelPackage",
      "sagemaker:CreateTrainingJob",
      "sagemaker:StopTrainingJob",
      "sagemaker:DescribeTrainingJob",
      "sagemaker:AddTags",
      "sagemaker:DeleteTags",
      "sagemaker:ListTags",
    ]
    resources = local.sagemaker_project_arns
  }

  statement {
    sid    = "BudgetsProject"
    effect = "Allow"
    actions = [
      "budgets:ViewBudget",
      "budgets:ModifyBudget",
      "budgets:TagResource",
      "budgets:UntagResource",
      "budgets:ListTagsForResource",
    ]
    resources = ["arn:aws:budgets::${local.acct}:budget/${local.p}-*"]
  }

  statement {
    sid    = "SecurityHubCustomFindingsOnly"
    effect = "Allow"
    actions = [
      "securityhub:EnableSecurityHub",
      "securityhub:DisableSecurityHub",
      "securityhub:UpdateSecurityHubConfiguration",
      "securityhub:BatchImportFindings",
      "securityhub:BatchUpdateFindings",
      "securityhub:GetFindings",
      "securityhub:TagResource",
      "securityhub:UntagResource",
      "securityhub:ListTagsForResource",
    ]
    resources = [
      "arn:aws:securityhub:${local.r}:${local.acct}:hub/default",
      "arn:aws:securityhub:${local.r}:${local.acct}:product/${local.acct}/default",
    ]
  }

  statement {
    sid    = "CloudTrailProjectTrail"
    effect = "Allow"
    actions = [
      "cloudtrail:CreateTrail",
      "cloudtrail:UpdateTrail",
      "cloudtrail:DeleteTrail",
      "cloudtrail:StartLogging",
      "cloudtrail:StopLogging",
      "cloudtrail:GetTrail",
      "cloudtrail:GetTrailStatus",
      "cloudtrail:PutEventSelectors",
      "cloudtrail:GetEventSelectors",
      "cloudtrail:AddTags",
      "cloudtrail:RemoveTags",
      "cloudtrail:ListTags",
    ]
    resources = ["arn:aws:cloudtrail:${local.r}:${local.acct}:trail/${local.p}-*"]
  }

  statement {
    sid    = "SecretsAndParametersProject"
    effect = "Allow"
    actions = [
      "secretsmanager:CreateSecret",
      "secretsmanager:DeleteSecret",
      "secretsmanager:DescribeSecret",
      "secretsmanager:PutSecretValue",
      "secretsmanager:GetSecretValue",
      "secretsmanager:GetResourcePolicy",
      "secretsmanager:TagResource",
      "secretsmanager:UntagResource",
      "ssm:PutParameter",
      "ssm:GetParameter",
      "ssm:GetParameters",
      "ssm:DeleteParameter",
      "ssm:AddTagsToResource",
      "ssm:RemoveTagsFromResource",
      "ssm:ListTagsForResource",
    ]
    resources = [
      "arn:aws:secretsmanager:${local.r}:${local.acct}:secret:${local.p}/*",
      "arn:aws:ssm:${local.r}:${local.acct}:parameter/${local.p}/*",
    ]
  }

  # Local PyRIT runs (judge/attacker). The IAM actions used by the Anthropic
  # SDK's Bedrock client are re-verified in Phase 6 before first use.
  statement {
    sid       = "BedrockInvokeJudgeModel"
    effect    = "Allow"
    actions   = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    resources = local.bedrock_arns
  }

  statement {
    sid       = "QuotaIncreaseSageMakerOnly"
    effect    = "Allow"
    actions   = ["servicequotas:RequestServiceQuotaIncrease"]
    resources = ["arn:aws:servicequotas:${local.r}:${local.acct}:sagemaker/*"]
  }
}

# ===========================================================================
# Permissions boundary for workload roles (Lambda, CodeBuild, SageMaker,
# Step Functions, EventBridge). A ceiling, not a grant: each role still has
# its own least-privilege policy. Wildcards here limit, they do not grant.
# A permissions boundary must be ONE managed policy (it cannot be split), so
# it must stay under 6,144 non-whitespace characters. Check before adding:
#   infra/bootstrap/identity-center/check_policy_sizes.sh
# ===========================================================================
data "aws_iam_policy_document" "boundary" {
  statement {
    sid    = "S3ProjectData"
    effect = "Allow"
    actions = [
      "s3:GetObject",
      "s3:GetObjectVersion",
      "s3:GetObjectTagging",
      "s3:PutObject",
      "s3:PutObjectTagging",
      "s3:DeleteObject",
      "s3:ListBucket",
      "s3:GetBucketLocation",
    ]
    resources = ["arn:aws:s3:::${local.p}-*", "arn:aws:s3:::${local.p}-*/*"]
  }

  statement {
    sid    = "KmsUseProjectKeys"
    effect = "Allow"
    actions = [
      "kms:Encrypt",
      "kms:Decrypt",
      "kms:ReEncryptFrom",
      "kms:ReEncryptTo",
      "kms:GenerateDataKey",
      "kms:GenerateDataKeyWithoutPlaintext",
      "kms:DescribeKey",
      "kms:CreateGrant",
    ]
    resources = ["arn:aws:kms:${local.r}:${local.acct}:key/*"]
    condition {
      test     = "StringEquals"
      variable = "aws:ResourceTag/Project"
      values   = [local.p]
    }
  }

  statement {
    sid    = "LogsWrite"
    effect = "Allow"
    actions = [
      "logs:CreateLogGroup",
      "logs:CreateLogStream",
      "logs:PutLogEvents",
      "logs:DescribeLogStreams",
    ]
    resources = local.project_log_groups
  }

  # APIs that do not support resource-level permissions, so Resource must be
  # "*" (AWS documented). Merged into one statement to stay under the 6,144
  # character boundary limit; each group below says who needs it.
  statement {
    sid    = "NoResourceLevelPermissions"
    effect = "Allow"
    actions = [
      # Step Functions log delivery to CloudWatch Logs.
      "logs:CreateLogDelivery",
      "logs:GetLogDelivery",
      "logs:UpdateLogDelivery",
      "logs:DeleteLogDelivery",
      "logs:ListLogDeliveries",
      "logs:PutResourcePolicy",
      "logs:DescribeResourcePolicies",
      "logs:DescribeLogGroups",
      # ECR login token and Inspector finding queries (account-level).
      "ecr:GetAuthorizationToken",
      "inspector2:ListFindings",
      "inspector2:ListCoverage",
      # SageMaker endpoint ENIs in the isolated subnet.
      "ec2:CreateNetworkInterface",
      "ec2:CreateNetworkInterfacePermission",
      "ec2:DeleteNetworkInterface",
      "ec2:DeleteNetworkInterfacePermission",
      "ec2:DescribeNetworkInterfaces",
      "ec2:DescribeVpcs",
      "ec2:DescribeDhcpOptions",
      "ec2:DescribeSubnets",
      "ec2:DescribeSecurityGroups",
      # Endpoint reaper Lambda lists endpoints and training jobs account-wide.
      "sagemaker:ListEndpoints",
      "sagemaker:ListTrainingJobs",
    ]
    resources = ["*"]
  }

  statement {
    sid    = "EcrProjectImages"
    effect = "Allow"
    actions = [
      "ecr:BatchGetImage",
      "ecr:GetDownloadUrlForLayer",
      "ecr:BatchCheckLayerAvailability",
      "ecr:InitiateLayerUpload",
      "ecr:UploadLayerPart",
      "ecr:CompleteLayerUpload",
      "ecr:PutImage",
      "ecr:DescribeImages",
      "ecr:DescribeImageScanFindings",
    ]
    resources = ["arn:aws:ecr:${local.r}:${local.acct}:repository/${local.p}-*"]
  }

  # Pull the AWS vLLM DLC base image (AWS-owned DLC registry account).
  statement {
    sid       = "EcrPullAwsDlcBase"
    effect    = "Allow"
    actions   = ["ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
    resources = ["arn:aws:ecr:${local.r}:763104351884:repository/vllm"]
  }

  statement {
    sid    = "SageMakerProject"
    effect = "Allow"
    actions = [
      "sagemaker:CreateModel",
      "sagemaker:DeleteModel",
      "sagemaker:DescribeModel",
      "sagemaker:CreateEndpointConfig",
      "sagemaker:DeleteEndpointConfig",
      "sagemaker:DescribeEndpointConfig",
      "sagemaker:CreateEndpoint",
      "sagemaker:DeleteEndpoint",
      "sagemaker:DescribeEndpoint",
      "sagemaker:InvokeEndpoint",
      "sagemaker:CreateModelPackage",
      "sagemaker:UpdateModelPackage",
      "sagemaker:DescribeModelPackage",
      "sagemaker:DescribeModelPackageGroup",
      "sagemaker:CreateTrainingJob",
      "sagemaker:DescribeTrainingJob",
      "sagemaker:StopTrainingJob",
      "sagemaker:AddTags",
      "sagemaker:ListTags",
    ]
    resources = local.sagemaker_project_arns
  }

  statement {
    sid       = "PassSageMakerExecutionRole"
    effect    = "Allow"
    actions   = ["iam:PassRole"]
    resources = ["arn:aws:iam::${local.acct}:role/${local.p}-*"]
    condition {
      test     = "StringEquals"
      variable = "iam:PassedToService"
      values   = ["sagemaker.amazonaws.com"]
    }
  }

  statement {
    sid       = "InvokeProjectLambdas"
    effect    = "Allow"
    actions   = ["lambda:InvokeFunction", "lambda:InvokeFunctionUrl"]
    resources = ["arn:aws:lambda:${local.r}:${local.acct}:function:${local.p}-*"]
  }

  statement {
    sid    = "StepFunctionsProject"
    effect = "Allow"
    actions = [
      "states:StartExecution",
      "states:DescribeExecution",
    ]
    resources = [
      "arn:aws:states:${local.r}:${local.acct}:stateMachine:${local.p}-*",
      "arn:aws:states:${local.r}:${local.acct}:execution:${local.p}-*:*",
    ]
  }

  statement {
    sid    = "CodeBuildProject"
    effect = "Allow"
    actions = [
      "codebuild:StartBuild",
      "codebuild:StopBuild",
      "codebuild:BatchGetBuilds",
    ]
    resources = ["arn:aws:codebuild:${local.r}:${local.acct}:project/${local.p}-*"]
  }

  # Step Functions ".sync" CodeBuild integration manages this AWS-named rule.
  statement {
    sid       = "StepFunctionsSyncRule"
    effect    = "Allow"
    actions   = ["events:PutTargets", "events:PutRule", "events:DescribeRule"]
    resources = ["arn:aws:events:${local.r}:${local.acct}:rule/StepFunctionsGetEventsForCodeBuildStartBuildRule"]
  }

  statement {
    sid       = "SecurityHubImportFindings"
    effect    = "Allow"
    actions   = ["securityhub:BatchImportFindings"]
    resources = ["arn:aws:securityhub:${local.r}:${local.acct}:product/${local.acct}/default"]
  }

  statement {
    sid       = "BedrockJudge"
    effect    = "Allow"
    actions   = ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"]
    resources = local.bedrock_arns
  }

  statement {
    sid    = "ProjectSecretsAndParameters"
    effect = "Allow"
    actions = [
      "secretsmanager:GetSecretValue",
      "ssm:GetParameter",
      "ssm:GetParameters",
    ]
    resources = [
      "arn:aws:secretsmanager:${local.r}:${local.acct}:secret:${local.p}/*",
      "arn:aws:ssm:${local.r}:${local.acct}:parameter/${local.p}/*",
    ]
  }

  statement {
    sid       = "CustomMetrics"
    effect    = "Allow"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]
    condition {
      test     = "StringEquals"
      variable = "cloudwatch:namespace"
      values   = ["ModelCustoms"]
    }
  }
}
