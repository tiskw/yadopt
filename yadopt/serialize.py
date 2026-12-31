"""
yadopt.serialize - serialize and deserialize parsed command line arguments.
"""
from __future__ import annotations

# Import standard libraries.
import builtins
import dataclasses
import datetime
import getpass
import gzip
import json
import platform
import socket
import subprocess

# For type hinting.
from collections.abc import Callable
from typing          import Any

# Import custom modules.
from .datamodel import make_yadoptargs_data
from .dtypes    import Path
from .errors    import YadOptError
from .toml      import dump_toml, load_toml
from .typehint  import strtobool
from .version   import __version__
from .yadopt    import YadOptArgs, parse

# Declare published functions and variables.
__all__ = ["save", "load"]


def save(path: str | Path, args: YadOptArgs, metadata: bool = True, indent: int = 4) -> None:
    """
    Save the parsed command line arguments as a file.

    Args:
        path     (str | Path): [IN] Destination path.
        args     (YadOptArgs): [IN] Parsed command line arguments to be saved.
        metadata (bool)      : [IN] If True, include metadata information in the output file.
        indent   (int)       : [IN] Indent size of the output JSON file.
    """
    # Convert the given path as an instance of Path.
    path_out: Path = Path(path) if isinstance(path, str) else path

    # Validate the file format.
    if not any(path_out.name.endswith(sfx) for sfx in [".json", ".json.gz", ".toml", ".toml.gz"]):
        raise YadOptError.InvalidFileFormat(suffix=path_out.suffix)

    # Determine the open function.
    open_fn: Callable = gzip.open if path_out.suffix.endswith(".gz") else open

    # Generate a dictionary from the parsed arguments.
    data_dict: dict[str, Any] = generate_dict_from_parsed_args(args, metadata)

    # Save as a JSON/TOML file.
    if any(path_out.name.endswith(sfx) for sfx in [".json", ".json.gz"]):
        with open_fn(path_out, "wt") as ofp:
            json.dump(data_dict, ofp, indent=indent)
    elif any(path_out.name.endswith(sfx) for sfx in [".toml", ".toml.gz"]):
        with open_fn(path_out, "wt", encoding="utf-8") as ofp:
            ofp.write(dump_toml(data_dict))


def load(path: str | Path) -> YadOptArgs:
    """
    Load a parsed command line arguments from a file.

    Args:
        path (str | Path): [IN] Source path.

    Returns:
        (YadOptArgs): Restored parsed command line arguments.
    """
    # Convert the given path as an instance of Path.
    path_out: Path = Path(path) if isinstance(path, str) else path

    # Validate the file format (only checking the suffix).
    if not any(path_out.name.endswith(sfx) for sfx in [".json", ".json.gz", ".toml", ".toml.gz"]):
        raise YadOptError.InvalidFileFormat(suffix=path_out.suffix)

    # Determine the open function.
    open_fn: Callable = gzip.open if path_out.suffix.endswith(".gz") else open

    # Load the given file as a dictionary.
    if any(path_out.name.endswith(sfx) for sfx in [".json", ".json.gz"]):
        with open_fn(path_out, "rt") as ifp:
            data_dict = json.load(ifp)
    if any(path_out.name.endswith(sfx) for sfx in [".toml", ".toml.gz"]):
        with open_fn(path_out, "rb") as ifp:
            data_dict = load_toml(ifp)

    # If the loaded data is in the legacy format (2026.01.05, 2026.09.26), restore it accordingly.
    if any(path_out.name.endswith(sfx) for sfx in [".toml", ".toml.gz"]):
        if (args_regacy := from_20260105_format(data_dict)) is not None:
            return args_regacy
        if (args_regacy := from_20260926_format(data_dict)) is not None:
            return args_regacy

    # Validate the loaded structure.
    validate_persisted_data(data_dict)

    return generate_parsed_args_from_dict(data_dict)


def generate_dict_from_parsed_args(args: YadOptArgs, metadata: bool) -> dict[str, Any]:
    """
    Generate a dictionary from the parsed command line arguments.

    Args:
        args     (YadOptArgs): [IN] Parsed command line arguments.
        metadata (bool)      : [IN] If True, include metadata information in the output dictionary.

    Returns:
        (dict[str, Any]): Dictionary containing the parsed arguments and metadata.
    """
    # Get the groups dictionary from the YadOptArgs instance.
    groups: dict[str, list[str]] = getattr(args, "_groups_", {})

    # Create an output dictionary with group names as keys and empty lists as values.
    data_dict: dict[str, Any] = {group_name: {} for group_name in groups.keys()}

    for group_name, names in groups.items():

        # Iterate over the names in the group.
        for name in filter(lambda name: hasattr(args, name), names):

            # Get the value of the attribute from the YadOptArgs instance.
            value: Any = encode_value(getattr(args, name))

            # Append the (name, value) tuple to the corresponding group in the output dictionary.
            data_dict[group_name][name] = value

    # Add data type information to the output dictionary.
    data_dict["_YADOPT_DATA_TYPES_"] = {name: get_data_type(value) for name, value in vars(args).items()}

    # Add dataclass information to the output dictionary.
    data_dict["_YADOPT_DATACLASS_INFO_"] = {
        "class_name": args.__class__.__name__,
    }

    # Add metadata information to the output dictionary.
    data_dict["_YADOPT_METADATA_"] = get_metadata(metadata)

    return data_dict


def generate_parsed_args_from_dict(data_dict: dict[str, Any]) -> YadOptArgs:
    """
    Generate a YadOptArgs instance from the given dictionary.

    Args:
        data_dict (dict[str, Any]): [IN] Dictionary containing the parsed arguments and metadata

    Returns:
        (YadOptArgs): Restored parsed command line arguments.
    """
    # Extract the body of the data dictionary.
    data_dict_body: dict[str, Any] = {}
    for group_name, values in data_dict.items():
        if not (group_name.startswith("_") and group_name.endswith("_")):
            data_dict_body.update(values)

    # Decode the values in the body of the data dictionary.
    for key in data_dict_body:
        data_dict_body[key] = decode_value(key, data_dict_body[key], data_dict["_YADOPT_DATA_TYPES_"])

    # Determine the dataclass type based on the stored class name.
    dataclass_name: str = data_dict["_YADOPT_DATACLASS_INFO_"]["class_name"]
    if dataclass_name != YadOptArgs.__name__:
        dataclass_type = dataclasses.make_dataclass(cls_name=dataclass_name, fields=[], eq=False, bases=(YadOptArgs,))
    else:
        dataclass_type = YadOptArgs

    # Create a groups dictionary from the data dictionary.
    groups: dict[str, list[str]] = {group_name: list(values.keys()) for group_name, values in data_dict.items()}

    return make_yadoptargs_data(data_dict_body, groups, dataclass_type)


def encode_value(value: Any) -> Any:
    """
    Convert the value to a safer representation for JSON/TOML serialization.

    Args:
        value (Any): [IN] Value to be encoded.

    Returns:
        (Any): Encoded value suitable for JSON/TOML serialization.
    """
    # Case 1: None type.
    if value is None:
        return "None"

    # Case 2: List of values.
    if isinstance(value, list) and len(value) > 0:
        return [encode_value(v) for v in value]

    # Case 3: Path type.
    if isinstance(value, Path):
        return str(value)

    # Otherwise, return the value as is.
    return value


def decode_value(name: str, value: Any, dict_data_types: dict) -> Any:
    """
    Convert the encoded value back to its original representation.

    Args:
        value (Any): [IN] Encoded value.

    Returns:
        (Any): Decoded value in its original representation.
    """
    # Case 1: Unknown name (logically unreachable path).
    if name not in dict_data_types:
        return value

    # Case 2: List of values.
    if isinstance(value, list) and isinstance(dict_data_types[name], list):

        # Raise an error if the length of the value list and the type list are not the same.
        types: list = dict_data_types[name]
        if len(value) != len(types):
            raise YadOptError.InvalidTomlFile(reason=f"Type information mismatch: {name}")

        # Decode all elements in the list.
        return [decode_value(name, v, {name: type_name}) for v, type_name in zip(value, types)]

    # Case 3: None type.
    if dict_data_types[name] == "NoneType":
        return None

    # Case 4: Boolean type.
    if dict_data_types[name] == "bool":
        return value if isinstance(value, bool) else strtobool(str(value))

    # Case 5: Path type.
    if dict_data_types[name] == "Path":
        return Path(value)

    # Case 6: Built-in types.
    if hasattr(builtins, dict_data_types[name]):
        return getattr(builtins, dict_data_types[name])(value)

    # Otherwise, return the value as is.
    return value


def validate_persisted_data(data_dict: dict[str, Any]) -> None:
    """
    Validate persisted JSON/TOML data before restoration.
    """
    # Case 1: The top-level object must be a dictionary containing "parsed" and "groups" keys.
    if not isinstance(data_dict, dict):
        raise YadOptError.InvalidTomlFile(reason="Top-level persisted object must be a dictionary.")

    # Case 2: Validate required internal sections.
    for section in ("_YADOPT_METADATA_", "_YADOPT_DATACLASS_INFO_", "_YADOPT_DATA_TYPES_"):
        if section not in data_dict:
            raise YadOptError.InvalidTomlFile(reason=f"Missing '{section}' key.")
        if not isinstance(data_dict[section], dict):
            raise YadOptError.InvalidTomlFile(reason=f"The '{section}' key must be a dictionary.")

    # Case 3: Each group in the top-level dictionary must be a dictionary.
    for group_name in filter(lambda name: not name.startswith("_YADOPT_"), data_dict.keys()):
        if not isinstance(data_dict[group_name], dict):
            raise YadOptError.InvalidTomlFile(reason=f"The parsed entry {group_name} must be a dictionary.")

    # Case 4: Validate the dataclass information.
    class_info = data_dict["_YADOPT_DATACLASS_INFO_"]
    if not isinstance(class_info.get("class_name"), str):
        raise YadOptError.InvalidTomlFile(reason="Missing or invalid dataclass class name.")


def get_data_type(value: Any) -> str | list:
    """
    Get the string expression of the data type.
    """
    # If the given value is a list, returns the data type of the element.
    if isinstance(value, list):
        return [get_data_type(v) for v in value]

    return "Path" if isinstance(value, Path) else type(value).__name__


def get_metadata(contains_extra: bool = True) -> dict[str, str]:
    """
    Returns metadata information.

    Args:
        contains_extra (bool): [IN] If True, include extra metadata information.

    Returns:
        (dict[str, str]): Metadata dictionary.
    """
    def get_datetime_str() -> str:
        """
        Returns datetime string with timezone.
        """
        # Get the current time in UTC timezone, convert it to the system timezone, and stringify.
        return datetime.datetime.now(datetime.timezone.utc).astimezone().strftime("%Y/%m/%d %H:%M:%S %Z")

    def get_git_hash() -> str:
        """
        Get git information.
        """
        output: bytes = run_command(["git", "rev-parse", "HEAD"])
        return "???" if len(output)== 0 else output.decode().strip()

    def get_git_changed() -> str:
        """
        Returns 'true' if Git status is 'changed' otherwise 'false'.
        """
        output: bytes = run_command(["git", "status", "--porcelain"])
        return "false" if len(output) == 0 else "true"

    def get_username() -> str:
        """
        Get username.
        """
        try:
            return getpass.getuser()
        except (ImportError, KeyError, OSError):
            return "???"

    def run_command(tokens: list[str]) -> bytes:
        """
        Run the given command as a shell command.
        """
        try:
            return subprocess.run(tokens, check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout
        except (subprocess.SubprocessError, FileNotFoundError):
            return b"???"

    # Generate the metadata dictionary with YadOpt version and timestamp.
    result = {"yadopt_version": __version__, "timestamp": get_datetime_str()}

    # Add extra metadata information if requested.
    if contains_extra:
        result |= {"hostname"   : socket.gethostname(),
                   "username"   : get_username(),
                   "platform"   : platform.platform(),
                   "python_ver" : platform.python_version(),
                   "git_hash"   : get_git_hash(),
                   "git_changed": get_git_changed()}

    return result


def from_20260105_format(data_dict: dict) -> YadOptArgs | None:
    """
    Restore a parsed command line arguments from a legacy TOML file (2026.01.05 format).

    Args:
        data_dict (dict): [IN] Loaded JSON/TOML data as a dictionary.

    Returns:
        (YadOptArgs | None): Restored arguments if the format matches, otherwise None.
    """
    # Check if the data_dict has the expected keys for the legacy format.
    if set(data_dict.keys()) != {"YadOptArgs", "Metadata"}:
        return None

    # Extract the argv from the dictionary and check its type.
    argv = data_dict["YadOptArgs"]["argv"]
    if not isinstance(argv, list) or not all(isinstance(arg, str) for arg in argv):
        return None

    # Extract the docstr from the dictionary and check its type.
    docstr = data_dict["YadOptArgs"]["docstr"]
    if not isinstance(docstr, str):
        return None

    # Parse the argument vector using the docstr.
    return parse(docstr, argv[1:])


def from_20260926_format(data_dict: dict) -> YadOptArgs | None:
    """
    Restore a parsed command line arguments from a legacy TOML file (2026.09.26 format).

    Args:
        data_dict (dict): [IN] Loaded JSON/TOML data as a dictionary.

    Returns:
        (YadOptArgs | None): Restored arguments if the format matches, otherwise None.
    """
    def decode_legacy_value(value: Any) -> Any:
        """
        Restore values using the 2026.09.26 decoding rules.
        """
        # Case 1: List of values.
        if isinstance(value, list):
            return [decode_legacy_value(v) for v in value]

        # Case 2: None type.
        if isinstance(value, str) and (value == '"None"'):
            return None

        # Case 3: Path type.
        if isinstance(value, str) and value.startswith("Path(") and value.endswith(")"):
            return Path(value[5:-1])

        return value

    # Check whether this is the previous format.
    if "_YADOPT_DATA_TYPES_" in data_dict:
        return None
    if ("_YADOPT_METADATA_" not in data_dict) or ("_YADOPT_DATACLASS_INFO_" not in data_dict):
        return None

    # Get the dataclass information.
    class_info: dict[str, str] = data_dict["_YADOPT_DATACLASS_INFO_"]
    if not isinstance(class_info, dict):
        return None

    # Get the class name.
    class_name: str | None = class_info.get("class_name")
    if not isinstance(class_name, str):
        return None

    # Initialize the arguments dictionary and groups dictionary.
    args_dict: dict[str, Any]       = {}
    groups   : dict[str, list[str]] = {}

    # Extract argument values and group information.
    for group_name, values in data_dict.items():

        # Skip metadata and dataclass information groups.
        if group_name.startswith("_") and group_name.endswith("_"):
            continue

        # Validate the structure of the values.
        if not isinstance(values, dict):
            return None

        # Store the group information and decode the values.
        groups[group_name] = list(values.keys())

        # Decode the values using the legacy decoding rules.
        for name, value in values.items():
            args_dict[name] = decode_legacy_value(value)

    # Restore the dataclass name.
    base_cls = YadOptArgs if (class_name == YadOptArgs.__name__) else dataclasses.make_dataclass(
        cls_name = class_name,
        fields   = [],
        eq       = False,
        bases    = (YadOptArgs,),
    )

    return make_yadoptargs_data(args_dict, groups, base_cls)


# vim: expandtab tabstop=4 shiftwidth=4 fdm=marker
