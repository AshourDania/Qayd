{#
  By default dbt would name the schema "main_silver". This keeps the
  name exactly as written in dbt_project.yml: "silver", "gold".
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {{ custom_schema_name if custom_schema_name else target.schema }}
{%- endmacro %}
