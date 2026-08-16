from __future__ import annotations

import importlib.util
import json
import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "deploy/aws/classify_infrastructure_change.py"


def load_policy_module():
    spec = importlib.util.spec_from_file_location("classify_infrastructure_change", MODULE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError("classification module cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def change(logical_id: str, resource_type: str, action: str = "Modify", replacement: str | None = "False", property_names: tuple[str, ...] = ("Tags",)) -> dict:
    details = []
    scope = []
    after_context = None
    if action == "Modify":
        for name in property_names:
            attribute = "Tags" if name == "Tags" else "Properties"
            target = {"Attribute": attribute, "RequiresRecreation": "Never"}
            if attribute == "Properties":
                target["Name"] = name
            details.append(
                {
                    "Target": target,
                    "Evaluation": "Static",
                    "ChangeSource": "DirectModification",
                }
            )
            scope.append(attribute)
    elif action == "Add":
        after_context = json.dumps({"Properties": {name: True for name in property_names}})
    return {
        "ResourceChange": {
            "Action": action,
            "LogicalResourceId": logical_id,
            "ResourceType": resource_type,
            "Replacement": replacement,
            "Details": details,
            "Scope": sorted(set(scope)),
            "AfterContext": after_context,
        }
    }


class InfrastructureChangePolicyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.policy = load_policy_module()

    def test_safe_add_and_in_place_modify_are_automatic(self) -> None:
        result = self.policy.classify_changes(
            [
                change("NewAlarm", "AWS::CloudWatch::Alarm", action="Add", replacement=None),
                change("RuntimeLogs", "AWS::Logs::LogGroup", property_names=("Tags",)),
                change("DataVolume", "AWS::EC2::Volume", property_names=("Size",)),
            ]
        )
        self.assertTrue(result["auto_apply"])
        self.assertEqual(result["classification"], "automatic_safe")
        self.assertEqual(result["modified_logical_ids"], ["DataVolume", "RuntimeLogs"])

    def test_delete_and_replacement_always_require_manual_approval(self) -> None:
        for candidate in (
            change("OldLogs", "AWS::Logs::LogGroup", action="Remove", replacement=None),
            change("Vpc", "AWS::EC2::VPC", replacement="True", property_names=("CidrBlock",)),
            change("Subnet", "AWS::EC2::Subnet", replacement="Conditional", property_names=("VpcId",)),
        ):
            with self.subTest(candidate=candidate):
                result = self.policy.classify_changes([candidate])
                self.assertFalse(result["auto_apply"])
                self.assertEqual(result["classification"], "manual_approval_required")

    def test_identity_secret_ssm_and_security_policy_resources_require_manual_approval(self) -> None:
        resource_types = (
            "AWS::IAM::Role",
            "AWS::SecretsManager::Secret",
            "AWS::KMS::Key",
            "AWS::SSM::Association",
            "AWS::SSM::Document",
            "AWS::S3::BucketPolicy",
            "AWS::SNS::TopicPolicy",
            "AWS::ECR::RepositoryPolicy",
            "AWS::EC2::SecurityGroup",
        )
        for resource_type in resource_types:
            with self.subTest(resource_type=resource_type):
                self.assertFalse(self.policy.classify_changes([change("Sensitive", resource_type)])["auto_apply"])

    def test_sensitive_adds_and_broad_family_types_fail_closed(self) -> None:
        candidates = (
            change(
                "PublicBucket",
                "AWS::S3::Bucket",
                action="Add",
                replacement=None,
                property_names=("PublicAccessBlockConfiguration",),
            ),
            change(
                "LaunchTemplate",
                "AWS::EC2::LaunchTemplate",
                action="Add",
                replacement=None,
                property_names=("LaunchTemplateData",),
            ),
            change(
                "LogForwarder",
                "AWS::Logs::SubscriptionFilter",
                action="Add",
                replacement=None,
                property_names=("DestinationArn",),
            ),
            change(
                "TopicPolicy",
                "AWS::SNS::TopicPolicy",
                action="Add",
                replacement=None,
                property_names=("PolicyDocument",),
            ),
        )
        for candidate in candidates:
            with self.subTest(candidate=candidate):
                self.assertFalse(self.policy.classify_changes([candidate])["auto_apply"])

    def test_runtime_or_access_properties_require_manual_approval(self) -> None:
        for property_name in (
            "IamInstanceProfile",
            "UserData",
            "ImageId",
            "KmsKeyId",
            "RepositoryPolicyText",
            "PublicAccessBlockConfiguration",
        ):
            with self.subTest(property_name=property_name):
                result = self.policy.classify_changes([change("Runtime", "AWS::EC2::Instance", property_names=(property_name,))])
                self.assertFalse(result["auto_apply"])

    def test_unknown_resource_type_or_missing_modify_details_fails_closed(self) -> None:
        unknown = change("Function", "AWS::Lambda::Function", action="Add", replacement=None)
        missing_details = change("Instance", "AWS::EC2::Instance")
        missing_details["ResourceChange"]["Details"] = []
        self.assertFalse(self.policy.classify_changes([unknown])["auto_apply"])
        self.assertFalse(self.policy.classify_changes([missing_details])["auto_apply"])

    def test_add_without_property_details_fails_closed(self) -> None:
        missing_context = change("Alarm", "AWS::CloudWatch::Alarm", action="Add", replacement=None)
        missing_context["ResourceChange"]["AfterContext"] = None
        self.assertFalse(self.policy.classify_changes([missing_context])["auto_apply"])

    def test_modify_rejects_non_property_attributes_even_when_tags_are_safe(self) -> None:
        candidate = change("Bucket", "AWS::S3::Bucket", property_names=("Tags",))
        candidate["ResourceChange"]["Scope"].append("DeletionPolicy")
        candidate["ResourceChange"]["Details"].append(
            {
                "Target": {"Attribute": "DeletionPolicy", "RequiresRecreation": "Never"},
                "Evaluation": "Static",
                "ChangeSource": "DirectModification",
            }
        )
        self.assertFalse(self.policy.classify_changes([candidate])["auto_apply"])

    def test_no_changes_is_a_noop_not_an_apply(self) -> None:
        result = self.policy.classify_changes([])
        self.assertFalse(result["auto_apply"])
        self.assertEqual(result["classification"], "no_changes")


if __name__ == "__main__":
    unittest.main()
