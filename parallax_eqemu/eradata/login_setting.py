"""One validation rule for registry values and the local helper wire format."""
import ipaddress

TAILNET = ipaddress.IPv4Network((100 << 24 | 64 << 16, 10))   # the tailnet range, 100.64/10


def private_or_tailnet(ip):
    """A private-network or tailnet IPv4 address; never loopback, link-local, unspecified, multicast or reserved."""
    special = ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast or ip.is_reserved
    return (ip.is_private and not special) or ip in TAILNET


def address(value):
    if value == "off:no":
        return ""
    host, _, registered = value.partition(":")
    try:
        valid = private_or_tailnet(ipaddress.IPv4Address(host))
    except ValueError:
        valid = False
    if not valid or registered != "yes":
        raise ValueError("Use a private or tailnet IPv4 address and confirm registration.")
    return host


def validate(value):
    if (not isinstance(value, dict) or set(value) != {"address", "registered"}
            or type(value["registered"]) is not bool or not isinstance(value["address"], str)):
        raise ValueError("Expected a shared login address and a registration flag.")
    if value["address"] or value["registered"]:
        if not value["registered"]:
            raise ValueError("Confirm shared login registration first.")
        address(value["address"] + ":yes")
    return dict(value)
