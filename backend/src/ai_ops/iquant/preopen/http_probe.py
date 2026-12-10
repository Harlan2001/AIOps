# -*- coding: utf-8 -*-
"""Actuator 健康端点采集（标准库 urllib，无额外依赖）。

负责取数与初步解析，不做最终判定；HTTP 失败时由上层转 SSH 兜底。
"""
import json
import urllib.error
import urllib.request


class HttpProbeError(Exception):
    """actuator 端点调用失败（网络/超时/非 JSON 等）。"""


def build_url(http_base, health_path):
    return "%s/%s" % (str(http_base).rstrip("/"), str(health_path).lstrip("/"))


def fetch_health(http_base, health_path, timeout):
    """GET /actuator/health，返回解析后的 JSON dict；失败抛 HttpProbeError。"""
    req = urllib.request.Request(
        build_url(http_base, health_path), method="GET",
        headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=int(timeout)) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        raise HttpProbeError("HTTP %s" % e.code)
    except urllib.error.URLError as e:
        raise HttpProbeError("网络错误：%s" % e.reason)
    except TimeoutError:
        raise HttpProbeError("请求超时")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        raise HttpProbeError("响应不是合法 JSON")
    if not isinstance(data, dict):
        raise HttpProbeError("响应不是 JSON 对象")
    return data


def critical_component_states(health_json, critical_components):
    """提取关键组件状态，缺失组件记 MISSING。返回 {component: status}。"""
    components = health_json.get("components") or {}
    states = {}
    for name in critical_components:
        comp = components.get(name)
        states[name] = comp.get("status", "MISSING") if isinstance(comp, dict) \
            else "MISSING"
    return states


def all_component_states(health_json):
    """返回全部组件状态映射，供前端展示。"""
    components = health_json.get("components") or {}
    return {
        name: (comp.get("status", "UNKNOWN") if isinstance(comp, dict)
               else "UNKNOWN")
        for name, comp in components.items()
    }
