#!/usr/bin/env python3
import json
import os
import sys

from jsonschema import ValidationError, validate


def validate_configs():
    # Path to the schema
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    schema_path = os.path.join(base_dir, "helm", "deployment-config.schema.json")

    if not os.path.exists(schema_path):
        print(f"Error: Schema file not found at {schema_path}")
        return 1

    with open(schema_path, "r") as f:
        schema = json.load(f)

    # Find all deployment-config.json files
    config_files = []
    for root, dirs, files in os.walk(base_dir):
        if "deployment-config.json" in files:
            config_files.append(os.path.join(root, "deployment-config.json"))

    if not config_files:
        print("No deployment-config.json files found.")
        return 0

    print(f"Validating {len(config_files)} configuration files...")

    errors = 0
    for config_file in config_files:
        relative_path = os.path.relpath(config_file, base_dir)
        try:
            with open(config_file, "r") as f:
                config_data = json.load(f)
            validate(instance=config_data, schema=schema)
            print(f"{relative_path} is valid.")
        except json.JSONDecodeError as e:
            print(f"{relative_path} is not a valid JSON: {e}")
            errors += 1
        except ValidationError as e:
            print(f"{relative_path} failed validation: {e.message}")
            errors += 1
        except Exception as e:
            print(f"{relative_path} encountered an error: {e}")
            errors += 1

    if errors > 0:
        print(f"\nTotal errors found: {errors}")
        return 1

    print("\nAll configuration files are valid.")
    return 0


if __name__ == "__main__":
    sys.exit(validate_configs())
