(function () {
    "use strict";

    const DEFAULT_PLATFORM_KEYS = new Set(["windows", "linux", "firmware", "autre"]);
    const ACTION_LABELS = Object.freeze({
        ssh: "SSH",
        web: "Web (URL)",
        teamviewer: "TeamViewer",
        remote_desktop: "Remote Desktop",
    });
    const PLUGIN_DEFINITIONS = Object.freeze([
        { key: "ssh", title: "SSH", badge: "SSH" },
        { key: "teamviewer", title: "TeamViewer", badge: "TV" },
        { key: "remote_desktop", title: "Remote Desktop", badge: "RDP" },
        { key: "web", title: "Web", badge: "WEB" },
    ].map((item) => Object.freeze(item)));

    function platformLabel(device) {
        return String(device?.device_subtype || device?.subtype || device?.type || "Autre").trim() || "Autre";
    }

    function normalizePlatform(value) {
        const normalized = String(value || "")
            .replaceAll(",", " ")
            .replace(/\s+/g, " ")
            .trim()
            .toLocaleLowerCase();
        return normalized || "autre";
    }

    function allowsOs(rawScope, devicePlatform) {
        const scope = Array.from(new Set(String(rawScope || "")
            .split(",")
            .map((item) => normalizePlatform(item))
            .filter(Boolean)));
        if (!scope.length) return true;
        const platform = normalizePlatform(devicePlatform);
        return scope.includes(platform) || (!DEFAULT_PLATFORM_KEYS.has(platform) && scope.includes("autre"));
    }

    function usesTerminal(action) {
        return Boolean(window.NMPSharedTerminal) && action?.target_kind === "builtin" && (action.target_value || action.action_key) === "ssh";
    }

    function actionIcon(action) {
        const key = action?.target_value || action?.action_key;
        return key === "remote_desktop" || !Object.hasOwn(ACTION_LABELS,key) ? "screen" : key;
    }

    function actionLabel(actionKey) {
        const key = String(actionKey || "").trim().toLowerCase();
        return ACTION_LABELS[key] || key.replaceAll("_", " ").replace(/\b\w/g, (character) => character.toUpperCase());
    }

    function actionsForDevice(schema, device) {
        const platform = platformLabel(device);
        return (schema?.actions || [])
            .filter((row) => allowsOs(row?.os_scope, platform))
            .map((row) => ({
                ...row,
                action_key: String(row?.action_key || "").trim().toLowerCase(),
                target_kind: String(row?.target_kind || "").trim().toLowerCase(),
                target_value: String(row?.target_value || row?.action_key || "").trim().toLowerCase(),
                sort_order: Number(row?.sort_order || 0),
            }))
            .filter((row) => Boolean(row.action_key))
            .sort((left, right) => Number(left.sort_order || 0) - Number(right.sort_order || 0)
                || String(left.label || left.action_key).localeCompare(String(right.label || right.action_key), undefined, { sensitivity: "base" }));
    }

    async function sshTargets(repo, devices) {
        await Promise.all([...new Set(devices.map(d=>d.device_type))].map(type=>repo.loadSchema(type)));
        return devices.filter(d=>builtinTargets(actionsForDevice(repo.getSchema(d.device_type), d)).has("ssh"));
    }

    function builtinTargets(actions) {
        return new Set((actions || [])
            .filter((action) => action?.target_kind === "builtin")
            .map((action) => action.target_value));
    }

    function pluginActionsForDevice(schema, device) {
        return actionsForDevice(schema, device)
            .filter((action) => action.target_kind === "builtin" && Object.hasOwn(ACTION_LABELS, action.target_value));
    }

    function resolveForDevice(device, schema, preferredActionKey = "", defaultActionKey = "") {
        const actions = actionsForDevice(schema, device);
        const normalize = (value) => String(value || "").trim().toLowerCase();
        const matches = (row, key) => Boolean(key) && (normalize(row?.action_key) === key || normalize(row?.target_value) === key);
        const selected = actions.find((row) => matches(row, normalize(preferredActionKey)))
            || actions.find((row) => matches(row, normalize(device?.action_double_click)))
            || actions.find((row) => matches(row, normalize(defaultActionKey)))
            || actions[0]
            || null;
        return { actions, selected };
    }

    function defaultActionForDevice(schema, device) {
        const actions = actionsForDevice(schema, device);
        const platform = normalizePlatform(platformLabel(device));
        const definition = (schema?.fields || []).find((item) => String(item?.field_key || "").trim().toLowerCase() === "action_default_by_os");
        try {
            const configured = String(JSON.parse(String(definition?.default_value || "{}"))?.[platform] || "").trim().toLowerCase();
            if (configured && actions.some((item) => item.action_key === configured || item.target_value === configured)) {
                return configured;
            }
        } catch (_) {
        }
        return actions.find((item) => item.is_default)?.action_key || actions[0]?.action_key || "";
    }

    function configuredDefaultActionForDevice(schema, device) {
        return resolveForDevice(device, schema, "", defaultActionForDevice(schema, device)).selected;
    }

    function runnableDefaultActionForDevice(schema, device) {
        const action = configuredDefaultActionForDevice(schema, device);
        return action && canRunActionForDevice(device, action) ? action : null;
    }

    function canRunActionForDevice(device, action) {
        if (!action) return false;
        const status = webStatus(device, action);
        return status.ok || (status.builtin === "ssh" && Boolean(builtinActionUrl(device, "ssh")));
    }

    function teamviewerId(device) {
        return String(device?.id_Teamviewer || device?.teamviewer_id || "").trim();
    }

    function canRunBuiltinAction(device, builtin) {
        const ip = String(device?.ip || "").trim();
        if (builtin === "teamviewer") return Boolean(teamviewerId(device));
        if (builtin === "web") return Boolean(String(device?.web_url || "").trim() || ip);
        if (builtin === "remote_desktop") return Boolean(ip);
        if (builtin === "ssh") return Boolean(ip);
        return false;
    }

    function webStatus(device, action) {
        const actionKey = String(action?.action_key || "").trim().toLowerCase();
        if (!actionKey) return { ok: false, builtin: "", hint: "Indisponible", message: "Action distante introuvable." };
        if (String(action?.target_kind || "").trim().toLowerCase() !== "builtin") {
            return { ok: false, builtin: "", hint: "Non supporté web", message: `Action ${actionKey} non supportée sur l'interface web.` };
        }
        const builtin = String(action?.target_value || actionKey).trim().toLowerCase();
        if (builtin === "ssh") {
            return { ok: false, builtin, hint: "Bientôt web", message: `${actionLabel(builtin)} n'est pas encore disponible depuis le navigateur.` };
        }
        if (!canRunBuiltinAction(device, builtin)) {
            return { ok: false, builtin, hint: "Informations manquantes", message: `Informations manquantes pour lancer ${actionLabel(builtin)}.` };
        }
        return { ok: true, builtin, hint: "", message: "" };
    }

    function resolveWebUrl({ ip, subtype, webUrl }) {
        const normalizedIp = String(ip || "").trim();
        const raw = String(webUrl || "").trim();
        if (!raw) return String(subtype || "").trim().toLowerCase() === "dsm" && normalizedIp ? `http://${normalizedIp}:5000` : (normalizedIp ? `http://${normalizedIp}` : "");
        const numeric = raw.match(/^:?(?<port>\d{1,5})$/);
        if (numeric?.groups?.port) {
            const port = Number(numeric.groups.port);
            return normalizedIp && port >= 1 && port <= 65535 ? `http://${normalizedIp}:${port}` : "";
        }
        if (/^[a-z][a-z0-9+.-]*:\/\//i.test(raw)) return raw;
        if (/^[^/\s:]+:\d{1,5}(?:[/?#]|$)/.test(raw)) return `http://${raw}`;
        if (raw.startsWith(":")) {
            const port = Number(raw.slice(1));
            return normalizedIp && port >= 1 && port <= 65535 ? `http://${normalizedIp}:${port}` : "";
        }
        if (raw.startsWith("/") && normalizedIp) return `http://${normalizedIp}${raw}`;
        return /^[^\s/]+(?:[/?#].*)?$/.test(raw) ? `http://${raw}` : raw;
    }

    function builtinActionUrl(device, builtin) {
        if (builtin === "ssh") {
            const host = String(device?.ip || "").trim();
            if (!/^[a-z0-9.:-]+$/i.test(host)) return "";
            const user = String(device?.ssh_user || "").trim();
            const address = host.includes(":") ? `[${host}]` : host;
            return `ssh://${user ? `${encodeURIComponent(user)}@` : ""}${address}`;
        }
        if (builtin === "teamviewer") {
            const id = teamviewerId(device);
            return id ? `https://start.teamviewer.com/${encodeURIComponent(id)}` : "";
        }
        return builtin === "web" ? resolveWebUrl({ ip: device?.ip, subtype: platformLabel(device), webUrl: device?.web_url }) : "";
    }

    function usesDirectSwitchWebAccess(device) {
        return ["1", "true", "yes", "oui", "on"].includes(String(device?.custom_data?.web_direct_no_proxy ?? "").trim().toLowerCase());
    }

    function shouldUseSwitchWebProxy(device) {
        return String(device?.device_type || "").trim().toLowerCase() === "switch" && !usesDirectSwitchWebAccess(device);
    }

    function switchWebProxyUrl(device, token) {
        const normalize = (value) => String(value || "").trim().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/\s+/g, "_").replace(/[^A-Za-z0-9_-]+/g, "_").replace(/_+/g, "_").replace(/^_+|_+$/g, "");
        const typeCode = String(device?.device_type || "").trim();
        const locator = normalize(device?.name) || normalize(device?.id);
        const sessionToken = String(token || "").trim();
        if (!typeCode || !locator || !sessionToken) return "";
        return `/devices/${encodeURIComponent(typeCode)}/${encodeURIComponent(locator)}/web-ui?token=${encodeURIComponent(sessionToken)}`;
    }

    window.NMPRemoteActions = Object.freeze({ pluginDefinitions: PLUGIN_DEFINITIONS, sshTargets, usesTerminal, actionIcon, platformLabel, normalizePlatform, allowsOs, actionLabel, actionsForDevice, builtinTargets, pluginActionsForDevice, resolveForDevice, defaultActionForDevice, configuredDefaultActionForDevice, runnableDefaultActionForDevice, canRunActionForDevice, canRunBuiltinAction, webStatus, resolveWebUrl, builtinActionUrl, usesDirectSwitchWebAccess, shouldUseSwitchWebProxy, switchWebProxyUrl });
}());
