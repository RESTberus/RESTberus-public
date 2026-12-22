"""OpenAPI specification manager.

Resolves OpenAPI specifications from the project's ``specs/`` directory.

Specs are organized as::
    specs/<system>/<chart>.json

Resolved content is cached in-memory to avoid repeated filesystem I/O.
"""

import asyncio
import json
import logging
from json.decoder import JSONDecodeError
from pathlib import Path

import yaml

from restberus.server.config import Settings
from restberus.server.errors import ApiSpecError
from restberus.server.telemetry.operation_matcher import OperationMatcher

logger = logging.getLogger(__name__)


class OpenAPISpecificationManager:
    """Load and cache OpenAPI specifications from the specs directory.

    Args:
        settings: Application settings.
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

        self._oas_cache: dict[tuple[str, str], dict] = {}
        self._dictionary_cache: dict[tuple[str, str], dict | None] = {}
        self._matcher_cache: dict[tuple[str, str], OperationMatcher] = {}

    @staticmethod
    def _list_dirs(path: Path) -> dict[str, Path]:
        """List all directories in the given path."""
        return {d.name: d for d in path.iterdir() if d.is_dir()}

    @staticmethod
    def _get_paths(system_dir: Path, service_name: str) -> tuple[Path, Path | None]:
        """Get the paths to the OpenAPI spec and dictionary for a given system and service name."""
        extensions = [".json", ".yaml", ".yml"]
        oas_path = None
        for ext in extensions:
            path = system_dir / f"{service_name}{ext}"
            if path.exists():
                oas_path = path
                break

        if not oas_path:
            raise ApiSpecError(f"OpenAPI spec not found for service '{service_name}'.")

        dictionary_path = system_dir / f"{service_name}.dict.json"
        if dictionary_path.exists():
            return oas_path, dictionary_path
        return oas_path, None

    @staticmethod
    async def _read_file(file_path: Path) -> str:
        try:
            return await asyncio.to_thread(file_path.read_text)
        except FileNotFoundError:
            raise ApiSpecError(f"File not found: {file_path}")
        except OSError as e:
            raise ApiSpecError(f"Error reading file: {file_path}") from e

    async def _parse_file(self, file_path: Path) -> dict:
        text = await self._read_file(file_path)

        if file_path.suffix == ".json":
            return json.loads(text)
        elif file_path.suffix == ".yaml" or file_path.suffix == ".yml":
            return yaml.safe_load(text)
        else:
            raise ApiSpecError(f"Unsupported file format: {file_path.suffix}")

    async def get_oas(self, system_name: str, service_name: str) -> dict:
        """Retrieve the OpenAPI specification for a system and service name.

        Args:
            system_name: System name
            service_name: Service name

        Returns:
            str: json string of the OpenAPI specification.

        Raises:
            ApiSpecError: If format is invalid or file cannot be found/read.
        """
        cache_key = (system_name, service_name)
        if cache_key in self._oas_cache:
            return self._oas_cache[cache_key]

        system_dirs = self._list_dirs(self.settings.specs_path)
        system_path = system_dirs.get(system_name)
        if not system_path:
            raise ApiSpecError(f"System '{system_name}' not found.")
        oas_path, _ = self._get_paths(system_path, service_name)

        try:
            data = await self._parse_file(oas_path)
        except (JSONDecodeError, yaml.YAMLError) as e:
            raise ApiSpecError(
                f"Failed to parse OpenAPI spec for system '{system_name}' and service '{service_name}'."
            ) from e

        self._oas_cache[cache_key] = data
        return data

    async def get_all_oas(self, system_name: str) -> dict[str, dict]:
        """Load every service's OpenAPI spec for a system, keyed by service name.

        Args:
            system_name: System name.

        Returns:
            Mapping of service name (spec file stem) to its parsed OpenAPI spec.

        Raises:
            ApiSpecError: If the system directory is not found.
        """
        system_dirs = self._list_dirs(self.settings.specs_path)
        system_path = system_dirs.get(system_name)
        if not system_path:
            raise ApiSpecError(f"System '{system_name}' not found.")

        specs: dict[str, dict] = {}
        for spec_path in sorted(system_path.iterdir()):
            if spec_path.name.endswith(".dict.json"):
                continue
            if spec_path.suffix not in (".json", ".yaml", ".yml"):
                continue
            service_name = spec_path.stem
            if service_name in specs:
                continue
            try:
                specs[service_name] = await self.get_oas(system_name, service_name)
            except ApiSpecError:
                logger.warning("Skipping unloadable spec %s", spec_path)
        return specs

    async def get_operation_matcher(self, system_name: str, service_name: str) -> OperationMatcher:
        """Return the :class:`OperationMatcher` for a system and service.

        Args:
            system_name: System name.
            service_name: Service name.

        Returns:
            The service's operation matcher.

        Raises:
            ApiSpecError: If the spec cannot be found or read.
        """
        cache_key = (system_name, service_name)
        matcher = self._matcher_cache.get(cache_key)
        if matcher is None:
            matcher = OperationMatcher(await self.get_oas(system_name, service_name))
            self._matcher_cache[cache_key] = matcher
        return matcher

    async def get_service_matchers(self, system_name: str) -> dict[str, OperationMatcher]:
        """Get all operation matchers for every service in a system, keyed by service name.

        Args:
            system_name: System name.

        Returns:
            Mapping of service name (spec file stem) to its cached operation matcher.

        Raises:
            ApiSpecError: If the system directory is not found.
        """
        specs = await self.get_all_oas(system_name)
        return {
            service_name: await self.get_operation_matcher(system_name, service_name)
            for service_name in specs
        }

    async def get_raw_oas(self, system_name: str, service_name: str) -> str:
        """Retrieve the OpenAPI specification for a system and service name.

        Args:
            system_name: System name
            service_name: Service name

        Returns:
            str: json string of the OpenAPI specification.

        Raises:
            ApiSpecError: If format is invalid or file cannot be found/read.
        """
        oas = await self.get_oas(system_name, service_name)
        return json.dumps(oas)

    async def get_dictionary(self, system_name: str, service_name: str) -> dict | None:
        """Get parsed dictionary metadata for a system/chart spec if available.

        Args:
            system_name: System name
            service_name: Service name

        Returns:
            dict: Dictionary to be used as fuzzer dictionary.

        Raises:
            ApiSpecError: If system not found or format is invalid or file cannot be found/read.
        """
        cache_key = (system_name, service_name)
        if cache_key in self._dictionary_cache:
            return self._dictionary_cache[cache_key]

        system_dirs = self._list_dirs(self.settings.specs_path)
        system_path = system_dirs.get(system_name)
        if not system_path:
            raise ApiSpecError(f"System '{system_name}' not found.")
        _, dictionary_path = self._get_paths(system_path, service_name)

        if dictionary_path is None:
            logger.info(
                "No dictionary found for system '%s' and service '%s'.",
                system_name,
                service_name,
            )
            return None

        try:
            data = await self._parse_file(dictionary_path)
        except (JSONDecodeError, yaml.YAMLError) as e:
            raise ApiSpecError(
                f"Failed to parse dictionary for system '{system_name}' and service '{service_name}'."
            ) from e

        self._dictionary_cache[cache_key] = data
        return data

    async def get_raw_dictionary(self, system_name: str, service_name: str) -> str | None:
        """Retrieve the OpenAPI specification for a system and service name.

        Args:
            system_name: System name
            service_name: Service name

        Returns:
            str: json string of the OpenAPI specification, empty json dict if not found.

        Raises:
            ApiSpecError: If format is invalid or file cannot be found/read.
        """
        dict_content = await self.get_dictionary(system_name, service_name)
        if dict_content is None:
            return None
        return json.dumps(dict_content)
