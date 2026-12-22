"""Test subscription routing without starting Mihomo or contacting providers."""
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


def load_routing():
    path = Path(__file__).resolve().parents[1] / "ufi-manager" / "sub_cleaner.py"
    spec = importlib.util.spec_from_file_location("sub_cleaner", path)
    cleaner = importlib.util.module_from_spec(spec)
    # The pure builder also runs on Windows and CI without the device dependencies.
    with patch.dict(sys.modules, {name: object() for name in ("fcntl", "aiohttp", "yaml")}):
        spec.loader.exec_module(cleaner)
    return cleaner._build_routing


build_routing = load_routing()
MAIN = "🚀 节点选择"


class SubscriptionRoutingTests(unittest.TestCase):
    def test_single_selector_keeps_regional_membership_and_order(self):
        tw = {"name": "🇹🇼 台湾-稳连", "type": "fallback", "proxies": ["tw1"]}
        us = {"name": "🇺🇸 美国-稳连", "type": "fallback", "proxies": ["us1", "us2"]}
        jp = {"name": "🇯🇵 日本-手动", "type": "select", "proxies": ["jp1", "jp2"]}
        groups, rules = build_routing([tw, us], [jp])
        self.assertEqual(groups, [
            {"name": MAIN, "type": "select",
             "proxies": [tw["name"], us["name"], jp["name"], "DIRECT"]},
            tw, us, jp,
        ])
        self.assertEqual(rules, [
            "GEOSITE,private,DIRECT", "GEOSITE,cn,DIRECT", "GEOIP,CN,DIRECT,no-resolve",
            f"MATCH,{MAIN}",
        ])

    def test_manual_only_without_fallback(self):
        group = {"name": "🇯🇵 日本-手动", "type": "select", "proxies": ["jp1"]}
        groups, rules = build_routing([], [group], "  # ignored\n\n")
        self.assertEqual(groups[0]["proxies"], [group["name"], "DIRECT"])
        self.assertEqual(groups[1:], [group])
        self.assertEqual(rules[-1], f"MATCH,{MAIN}")

    def test_pinned_proxy_targets_follow_selector(self):
        _, rules = build_routing([], [], """
            # User overrides precede the defaults
            DOMAIN-SUFFIX,lan.example,DIRECT
            DOMAIN,ads.example,REJECT
            DOMAIN,service.example,🤖 AI 专用
            DOMAIN,other.example,🇹🇼 台湾-稳连
            IP-CIDR,192.0.2.0/24,node-name,no-resolve
            GEOIP,LAN,DIRECT,no-resolve
        """)
        self.assertEqual(rules[:-4], [
            "DOMAIN-SUFFIX,lan.example,DIRECT",
            "DOMAIN,ads.example,REJECT",
            f"DOMAIN,service.example,{MAIN}",
            f"DOMAIN,other.example,{MAIN}",
            f"IP-CIDR,192.0.2.0/24,{MAIN},no-resolve",
            "GEOIP,LAN,DIRECT,no-resolve",
        ])

    def test_rule_modifiers_and_logical_expressions(self):
        _, rules = build_routing([], [], """
            IP-CIDR,192.0.2.0/24,DIRECT,src,no-resolve
            GEOIP,CN,REJECT-DROP,no-resolve,src
            IP-CIDR,198.51.100.0/24,node,src
            IP-CIDR,203.0.113.0/24,node,no-resolve,dst
            AND,((DOMAIN,service.example),(NETWORK,TCP)),node
            MATCH,node
        """)
        self.assertEqual(rules[:-4], [
            "IP-CIDR,192.0.2.0/24,DIRECT,src,no-resolve",
            "GEOIP,CN,REJECT-DROP,no-resolve,src",
            f"IP-CIDR,198.51.100.0/24,{MAIN},src",
            f"IP-CIDR,203.0.113.0/24,{MAIN},no-resolve,dst",
            f"AND,((DOMAIN,service.example),(NETWORK,TCP)),{MAIN}",
            f"MATCH,{MAIN}",
        ])
