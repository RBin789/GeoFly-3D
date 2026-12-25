"""The plugin's version number."""

import configparser
import os

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def plugin_version(metadata_path=None):
    """Return the plugin version from metadata.txt, or an empty string if unavailable."""
    if metadata_path is None:
        metadata_path = os.path.join(PLUGIN_DIR, "metadata.txt")
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(metadata_path, encoding="utf-8")
        return parser.get("general", "version", fallback="").strip()
    except configparser.Error:
        return ""
