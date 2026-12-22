# Specs Directory Guide

This directory contains:

- OpenAPI specification files used by restberus to configure test-generation tools.
- Optional dictionary files (`*.dict.json`) used to provide sample parameter values.

The goal of this document is to explain how these files are resolved and used at runtime.

## 1. Directory contract

restberus resolves specs from:

- `specs/<system>/<service_name>.<json|yaml|yml>`
- `specs/<system>/<service_name>.dict.json` (optional)

Where:

- `<system>` is the API system key (for example `train-ticket`, `market`, `restcountries`).
- `<service_name>` is the deployed API service name from Helm deployment config (`deployment-config.json -> api.service_name`).

## 2. Runtime flow: from experiment to tool container

### 2.1 Resolve OAS + dictionary from specs/

Resolution behavior in `open_api_manager.py`:

1. Find system directory under `settings.specs_path`.
2. Find OAS file by extension priority: `.json`, then `.yaml`, then `.yml`.
3. Look for optional dictionary at `<service_name>.dict.json`.
4. Parse JSON/YAML into objects.
5. Cache results in memory for the process lifetime.

If the OAS file is missing or parsing fails, an `ApiSpecError` is raised and the run fails.

If dictionary is missing, no error is raised and the run continues without a dictionary.

### 2.2 Inject into tool job

`ToolManager` creates ConfigMaps and mounts files into the tool pod:

- OAS content -> ConfigMap key `spec.json` -> mounted at `/app/spec.json`
- Dictionary content (if present) -> key `dictionary.json` -> mounted at `/app/dictionary.json`

## 3. Dictionary file format

Dictionary schema is defined in:

- `specs/dictionary.schema.json`

Format:

- Top-level keys are operations in the form `METHOD /path`.
- Each operation maps parameter names to arrays of values.
- Allowed value types: string, number, boolean.
- Each parameter value array requires at least 6 items (`minItems: 6`).

Minimal example:

```json
{
  "GET /users/{userId}": {
    "userId": ["u1", "u2", "u3", "u4", "u5", "u6"]
  },
  "POST /orders": {
    "orderType": ["standard", "express", "economy", "bulk", "priority", "overnight"],
    "quantity": [1, 2, 3, 4, 5, 6]
  }
}
```

Practical guidance:

- Keep parameter names aligned with OpenAPI parameter/body property names.
- Prefer realistic and diverse values over repeated placeholders.
- For nested bodies, include values for the leaf fields expected by the tool.

## 4. How to add a new service spec

Given a Helm service with:

- system: `train-ticket`
- deployment config: `api.service_name = ts-foo-service`

Add files:

- `specs/train-ticket/ts-foo-service.json` (or `.yaml`/`.yml`)
- `specs/train-ticket/ts-foo-service.dict.json` (optional)

Checklist:

1. File basename matches `api.service_name` exactly.
2. OAS is valid JSON/YAML and parseable.
3. Dictionary (if present) validates against schema.
4. Operation keys in dictionary match OAS operations (`METHOD /path`).

## 5. Validation

Validate specs and dictionaries using:

```bash
python3 scripts/validate_specs.py
```

Useful modes:

```bash
python3 scripts/validate_specs.py --type dict
python3 scripts/validate_specs.py --type openapi
python3 scripts/validate_specs.py specs/train-ticket/ts-auth-service.dict.json
python3 scripts/validate_specs.py -v
```

Notes:

- Dictionary validation uses `specs/dictionary.schema.json`.
- OpenAPI validation uses Spectral when available, then falls back to basic structural checks.

## 6. Common failure modes

- Wrong filename: service name does not match Helm `api.service_name`.
- Missing OAS file for a deployed service.
- Invalid JSON/YAML in OAS or dictionary.
- Dictionary keys that do not match operation shape (`METHOD /path`).
- Too few values per parameter (schema requires at least 6).

