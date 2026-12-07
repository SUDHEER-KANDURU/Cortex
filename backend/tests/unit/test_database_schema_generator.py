from cortex.pipeline.infrastructure.ast_parser import ParsedClass, ParsedFile, Language
from cortex.pipeline.infrastructure.database_schema_generator import DatabaseSchemaGenerator


def test_schema_fields_do_not_claim_inferred_types_as_detected() -> None:
    parsed_class = ParsedClass(
        name="AccountModel", file_path="models.py", line_start=1, line_end=4,
        base_classes=["Base"], attributes=["account_id", "enabled"],
    )
    generator = DatabaseSchemaGenerator()
    fields = generator._extract_fields(parsed_class)
    assert [field.name for field in fields] == ["account_id", "enabled"]
    assert all(field.confidence == "inferred" for field in fields)
    assert all(field.field_type == "Unknown" for field in fields)
    assert not any(field.is_foreign_key for field in fields)


def test_schema_generator_does_not_invent_table_names_or_default_columns() -> None:
    parsed = ParsedFile(
        path="models.py", language=Language.PYTHON,
        classes=[ParsedClass(
            name="AccountModel", file_path="models.py", line_start=1, line_end=3,
            base_classes=["Base"], attributes=["__tablename__"],
        )],
    )
    generator = DatabaseSchemaGenerator()
    entity = generator._detect_entities([parsed])[0]
    assert entity.table_name == ""
    assert entity.fields == []
