"""
Test for TOML in the save/load function.

Regular cases are covered in run_test_dataclass.py, however, broken TOML and
legacy TOML cannot be tested in run_test_dataclass.py. This script is for
testing those cases instead.
"""

# Import standard libraries.
import pathlib
import sys
import tempfile

# For type hinting.
from typing import TypeAlias

# Import Yadopt.
sys.path.append(".")
import yadopt

# Data type aliases.
Path: TypeAlias = pathlib.Path


def test_unicode_toml():
    """
    Round-trip a non-BMP character and an escaped control character through TOML.
    """
    docstr = "Options:\n    --label STR    Experiment label.\n"
    label = "run-\U0001F680\x7f"
    args = yadopt.parse(docstr, ["--label", label])

    with tempfile.TemporaryDirectory() as tmpdir:
        for suffix in ("toml", "toml.gz"):
            path = Path(tmpdir) / f"args.{suffix}"
            yadopt.save(path, args, metadata=False)
            assert yadopt.load(path).label == label


def test_broken_json():
    """
    Test for broken JSON format.
    """
    root: Path = Path(__file__).parent

    # Load config from JSON file.
    try:
        config = yadopt.load(root / "files" / "broken_json_file1.json")
    except yadopt.YadOptError.InvalidTomlFile:
        print("PASSED: Caught InvalidTomlFile error")


def test_broken_toml():
    """
    Test for broken TOML format.
    """
    root: Path = Path(__file__).parent

    # Load config from TOML file.
    for idx in range(1, 4):
        try:
            config = yadopt.load(root / "files" / f"broken_toml_file{idx}.toml")
        except yadopt.YadOptError.InvalidTomlFile:
            print("PASSED: Caught InvalidTomlFile error")

 
def test_legacy_toml_20260105():
    """
    Test for legacy TOML format.
    """
    root: Path = Path(__file__).parent

    # Load config from TOML file.
    args = yadopt.load(root / "files" / "args_20260105.toml")

    # Values in argv.
    assert args.model == "resnet34"
    assert args.num_epochs == 500
    assert args.optimizer == "radam"
    assert args.use_amp == True

    # Values not in argv (i.e. default values).
    assert args.dataset == "tiny-imagenet"
    assert args.weights is None
    assert args.lr == 1.0E-4


def test_legacy_toml_20260926():
    """
    Test for legacy TOML format.
    """
    root: Path = Path(__file__).parent

    # Load config from TOML file.
    args = yadopt.load(root / "files" / "args_20260926.toml")

    # Assertions.
    assert args.ckpt == Path("ckpt")
    assert args.epochs == 100
    assert args.model == "mlp"
    assert args.optimizer == "adamw"
    assert abs(args.lr - 1.0E-3) < 1.0E-10
    assert abs(args.weight_decay - 5.0E-4) < 1.0E-10
    assert args.batch_size == 64
    assert args.restore is None


if __name__ == "__main__":

    test_unicode_toml()

    # Test for broken JSON/TOML format.
    test_broken_json()
    test_broken_toml()

    # Test for legacy TOML format.
    test_legacy_toml_20260105()
    test_legacy_toml_20260926()


# vim: expandtab tabstop=4 shiftwidth=4 fdm=marker
