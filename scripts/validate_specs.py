#!/usr/bin/env python3
"""Validate dictionary and OpenAPI specification files.

This script validates:
- Dictionary files (*.dict.json) against the dictionary schema
- OpenAPI specifications (*.json, *.yaml) using Spectral (preferred) or basic checks
"""

import json
import logging
import subprocess
import sys
from pathlib import Path

try:
    import jsonschema
except ImportError:
    print("Error: jsonschema not installed. Install with: pip install jsonschema")
    sys.exit(1)

try:
    import yaml
except ImportError:
    print("Error: PyYAML not installed. Install with: pip install PyYAML")
    sys.exit(1)

logger = logging.getLogger(__name__)


def setup_logging(verbose: bool = False) -> None:
    """Configure logging."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(levelname)-8s %(message)s",
    )


def load_schema(schema_path: Path) -> dict:
    """Load JSON schema from file."""
    try:
        with open(schema_path, "r") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        logger.error(f"Failed to load schema {schema_path}: {e}")
        raise


def validate_dictionary_file(file_path: Path, schema: dict) -> bool:
    """Validate a dictionary file against the schema.

    Returns True if valid, False otherwise.
    """
    try:
        with open(file_path, "r") as f:
            dictionary = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        logger.error(f"Failed to load dictionary {file_path}: {e}")
        return False

    try:
        jsonschema.validate(instance=dictionary, schema=schema)
        logger.info(f"✓ {file_path.name}: Valid")
        return True
    except jsonschema.ValidationError as e:
        logger.error(
            f"✗ {file_path.name}: Schema validation failed\n"
            f"  Path: {list(e.path)}\n"
            f"  Error: {e.message}"
        )
        return False
    except jsonschema.SchemaError as e:
        logger.error(f"Schema error in {schema}: {e}")
        return False


def validate_openapi_file(file_path: Path, use_spectral: bool = True) -> bool:
    """Validate an OpenAPI specification file using Spectral (preferred) or basic checks.

    Args:
        file_path: Path to OpenAPI file
        use_spectral: If True, try to use Spectral; fall back to basic checks if unavailable

    For standalone Spectral validation, run:
      spectral lint <file>
    """
    # Try Spectral first if requested
    if use_spectral:
        try:
            result = subprocess.run(
                ["spectral", "lint", str(file_path), "--format", "json"],
                capture_output=True,
                text=True,
                timeout=10,
            )

            if result.returncode == 0:
                logger.info(f"✓ {file_path.name}: Spectral validation passed")
                return True
            else:
                # Parse spectral output
                try:
                    output = json.loads(result.stdout)
                    if isinstance(output, list):
                        errors = [e for e in output if e.get("severity") == "error"]
                        warnings = [e for e in output if e.get("severity") == "warn"]
                        if errors:
                            logger.error(
                                f"✗ {file_path.name}: Spectral found {len(errors)} error(s)"
                            )
                            for err in errors[:3]:
                                logger.error(f"  {err.get('message')} (at {err.get('range')})")
                            return False
                        elif warnings:
                            logger.warning(
                                f"⚠ {file_path.name}: Spectral found {len(warnings)} warning(s)"
                            )
                            return True
                except json.JSONDecodeError:
                    logger.debug(f"Could not parse spectral output for {file_path.name}")
                    return False
        except FileNotFoundError:
            logger.debug("Spectral not found, falling back to basic validation")
        except subprocess.TimeoutExpired:
            logger.warning(f"⚠ {file_path.name}: Spectral validation timed out")
            return False
        except Exception as e:
            logger.debug(f"Spectral validation failed: {e}")

    # Fall back to basic validation
    return _validate_openapi_basic(file_path)


def _validate_openapi_basic(file_path: Path) -> bool:
    """Basic OpenAPI validation (fallback when Spectral is unavailable)."""
    try:
        if file_path.suffix in [".yaml", ".yml"]:
            with open(file_path, "r") as f:
                spec = yaml.safe_load(f)
        else:
            with open(file_path, "r") as f:
                spec = json.load(f)
    except (OSError, json.JSONDecodeError, yaml.YAMLError) as e:
        logger.error(f"Failed to parse OpenAPI file {file_path}: {e}")
        return False

    # Basic checks
    if not isinstance(spec, dict):
        logger.error(f"✗ {file_path.name}: Root must be an object")
        return False

    if "openapi" not in spec and "swagger" not in spec:
        logger.error(f"✗ {file_path.name}: Missing 'openapi' or 'swagger' version")
        return False

    if "info" not in spec:
        logger.error(f"✗ {file_path.name}: Missing required 'info' field")
        return False

    if "paths" not in spec:
        logger.warning(f"⚠ {file_path.name}: Missing 'paths' field")

    logger.info(f"✓ {file_path.name}: Basic OpenAPI checks passed")
    return True


def find_dict_files(root: Path) -> list[Path]:
    """Find all dictionary files in a directory tree."""
    return sorted(root.glob("**/*.dict.json"))


def find_openapi_files(root: Path) -> list[Path]:
    """Find all OpenAPI spec files (excluding dictionaries and schema files)."""
    json_files = [
        p
        for p in root.glob("**/*.json")
        if not p.name.endswith(".dict.json") and p.name != "dictionary.schema.json"
    ]
    yaml_files = root.glob("**/*.{yaml,yml}")
    return sorted(list(json_files) + list(yaml_files))


def main() -> int:
    """Main entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Validate dictionary and OpenAPI specification files"
    )
    parser.add_argument(
        "path",
        type=Path,
        nargs="?",
        default=Path.cwd() / "specs",
        help="Path to specs directory or specific file (default: ./specs)",
    )
    parser.add_argument(
        "--type",
        choices=["dict", "openapi", "all"],
        default="all",
        help="Type of validation to run (default: all)",
    )
    parser.add_argument(
        "--no-spectral",
        action="store_true",
        help="Disable Spectral validation (use basic checks only)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Verbose output",
    )

    args = parser.parse_args()
    setup_logging(args.verbose)

    if not args.path.exists():
        logger.error(f"Path does not exist: {args.path}")
        return 1

    # Determine if validating a single file or directory
    if args.path.is_file():
        files_to_validate = [args.path]
        is_single_file = True
    else:
        files_to_validate = []
        is_single_file = False

    results = {"dict": [], "openapi": []}

    # Validate dictionary files
    if args.type in ["dict", "all"]:
        schema_path = Path(__file__).parent.parent / "specs" / "dictionary.schema.json"
        if not schema_path.exists():
            logger.error(f"Dictionary schema not found: {schema_path}")
            return 1

        schema = load_schema(schema_path)

        if is_single_file:
            dict_files = [f for f in files_to_validate if f.name.endswith(".dict.json")]
        else:
            dict_files = find_dict_files(args.path)

        if dict_files:
            logger.info(f"Validating {len(dict_files)} dictionary file(s)...")
            for file_path in dict_files:
                valid = validate_dictionary_file(file_path, schema)
                results["dict"].append((file_path, valid))

    # Validate OpenAPI files
    if args.type in ["openapi", "all"]:
        if is_single_file:
            openapi_files = [
                f
                for f in files_to_validate
                if (f.suffix in [".json", ".yaml", ".yml"] and not f.name.endswith(".dict.json"))
            ]
        else:
            openapi_files = find_openapi_files(args.path)

        if openapi_files:
            logger.info(f"Validating {len(openapi_files)} OpenAPI file(s)...")
            for file_path in openapi_files:
                valid = validate_openapi_file(file_path, use_spectral=not args.no_spectral)
                results["openapi"].append((file_path, valid))

    # Summary
    all_valid = all(v for _, v in results["dict"] + results["openapi"])

    if results["dict"] or results["openapi"]:
        dict_valid = sum(1 for _, v in results["dict"] if v)
        dict_total = len(results["dict"])
        openapi_valid = sum(1 for _, v in results["openapi"] if v)
        openapi_total = len(results["openapi"])

        if dict_total > 0:
            logger.info(f"Dictionary files: {dict_valid}/{dict_total} valid")
        if openapi_total > 0:
            logger.info(f"OpenAPI files: {openapi_valid}/{openapi_total} valid")

        return 0 if all_valid else 1
    else:
        logger.warning("No files to validate")
        return 1


if __name__ == "__main__":
    sys.exit(main())
