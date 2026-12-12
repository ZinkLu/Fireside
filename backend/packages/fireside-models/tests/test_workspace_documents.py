from fireside_models.rule import DocumentTypeSchema, base_world_schema, resolve_rule_schema
from fireside_models.rule import check_rule_id
from fireside_kernel.errors import ValidationError
import pytest


def test_platform_types_and_author_defined_schema():
    assert [t.key for t in base_world_schema().doc_types] == ["text", "character", "item", "table_ui"]
    type_def = DocumentTypeSchema(key="ship", label="Ship")
    assert [t.key for t in resolve_rule_schema("ships", extra_doc_types=[type_def]).doc_types] == [
        "text",
        "character",
        "ship",
        "table_ui",
    ]


@pytest.mark.parametrize("name", ["a", "Owl", "../house", "a" * 65])
def test_rule_identifiers(name):
    with pytest.raises(ValidationError):
        check_rule_id(name)
    assert check_rule_id("house-5e") == "house-5e"
