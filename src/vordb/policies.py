"""Governance vocabulary for stored data."""

from __future__ import annotations

from enum import Enum, auto

__all__ = [
    "AccessLevel",
    "DataRetentionPolicy",
    "DataSensitivity",
    "LicenseType",
    "UsagePermission",
]


class LicenseType(Enum):
    """Licence attached to a dataset."""

    CC_BY = "Creative Commons Attribution"
    CC_BY_SA = "Creative Commons Attribution-ShareAlike"
    CC_BY_ND = "Creative Commons Attribution-NoDerivs"
    CC_BY_NC = "Creative Commons Attribution-NonCommercial"
    CC0 = "Creative Commons Zero (Public Domain)"
    ODC_BY = "Open Data Commons Attribution"
    ODBL = "Open Database License"
    MIT = "MIT License"
    APACHE_2 = "Apache License 2.0"
    PROPRIETARY = "Proprietary License"
    UNKNOWN = "Unknown License"
    CUSTOM = "Custom License"


class AccessLevel(Enum):
    """Who may read the record."""

    PUBLIC = auto()
    INTERNAL = auto()
    RESTRICTED = auto()
    CONFIDENTIAL = auto()
    SENSITIVE = auto()
    CLASSIFIED = auto()


class UsagePermission(Enum):
    """What the record may be used for."""

    COMMERCIAL = auto()
    NON_COMMERCIAL = auto()
    RESEARCH = auto()
    EDUCATIONAL = auto()
    GOVERNMENT = auto()
    PERSONAL = auto()


class DataSensitivity(Enum):
    """Sensitivity classification of the record."""

    UNCLASSIFIED = auto()
    PERSONAL = auto()
    SENSITIVE = auto()
    PROTECTED = auto()
    CONFIDENTIAL = auto()
    SECRET = auto()
    TOP_SECRET = auto()


class DataRetentionPolicy(Enum):
    """How long the record must be kept."""

    NO_RETENTION = auto()
    SHORT_TERM = auto()
    MEDIUM_TERM = auto()
    LONG_TERM = auto()
    INDEFINITE = auto()
    LEGAL_HOLD = auto()
