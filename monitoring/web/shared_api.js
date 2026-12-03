(function () {
    const SESSION_EXPIRED_MESSAGE = "Session expirée. Veuillez vous reconnecter.";
    const SESSION_ERROR_DETAILS = ["invalid or expired session", "session invalide ou expiree",
        "session invalide ou expirée", SESSION_EXPIRED_MESSAGE.toLowerCase()];
    const TOKEN_ERROR_DETAILS = ["missing bearer token", "empty bearer token", "jeton bearer manquant", "jeton bearer vide"];
    function normalizeText(value) {
        return String(value || "").trim();
    }

    function escapeHtml(value) {
        return String(value || "")
            .replaceAll("&", "&amp;")
            .replaceAll("<", "&lt;")
            .replaceAll(">", "&gt;")
            .replaceAll('"', "&quot;")
            .replaceAll("'", "&#39;");
    }

    function authHeaders(token) {
        const normalizedToken = normalizeText(token);
        return normalizedToken ? { Authorization: `Bearer ${normalizedToken}` } : {};
    }

    function sessionFailureKind(detail) {
        const lowered = normalizeText(detail).toLowerCase();
        if (SESSION_ERROR_DETAILS.some(value => lowered.includes(value))) return "session";
        if (TOKEN_ERROR_DETAILS.some(value => lowered.includes(value))) return "token";
        return "";
    }

    function normalizeErrorMessage(message) {
        const normalized = normalizeText(message);
        const lowered = normalized.toLowerCase();
        if (!normalized) {
            return "Connexion impossible.";
        }
        if (lowered.includes("invalid credentials")) {
            return "Identifiants invalides.";
        }
        if (sessionFailureKind(normalized)) {
            return SESSION_EXPIRED_MESSAGE;
        }
        return normalized;
    }

    function persistToken(state, token, storageKey = "nmp_token") {
        const normalizedToken = normalizeText(token);
        if (state && typeof state === "object") {
            state.token = normalizedToken;
        }
        if (normalizedToken) {
            window.localStorage.setItem(storageKey, normalizedToken);
        } else {
            window.localStorage.removeItem(storageKey);
        }
        return normalizedToken;
    }

    function requestTargetLabel(path) {
        if (typeof path === "string") {
            return path || "/";
        }
        if (path && typeof path.url === "string") {
            return path.url || "/";
        }
        return "/";
    }

    function isAuthFailure(status, detail, token, path) {
        const kind = sessionFailureKind(detail);
        if (kind === "session") {
            return true;
        }
        if (Number(status) !== 401) return false;
        if (kind === "token") {
            return Boolean(normalizeText(token));
        }
        return /^\/auth\/me(?:\/|$)/.test(String(path || "").split("?", 1)[0]);
    }

    async function requestJson(path, options = {}, context = {}) {
        const sessionCurrent=()=>typeof context.getToken!=='function' || context.getToken()===context.token;
        const { errorPresentation = "dialog", ...requestOptions } = options;
        const normalizeMessage = typeof context.normalizeErrorMessage === "function"
            ? context.normalizeErrorMessage
            : normalizeErrorMessage;
        const mergedHeaders = {
            "Content-Type": "application/json",
            ...authHeaders(context.token),
            ...(options.headers || {}),
        };
        const method = String(options.method || "GET").toUpperCase();
        let response;
        try {
            response = await fetch(path, {
                ...requestOptions,
                headers: mergedHeaders,
            });
        } catch (error) {
            if (error?.name === "AbortError") throw error;
            const rawMessage = normalizeText(error && error.message ? error.message : error);
            const detail = rawMessage ? ` ${normalizeMessage(rawMessage)}` : "";
            const failure = new Error(`Connexion impossible vers ${requestTargetLabel(path).split("?")[0]} (${method}).${detail}`);
            if (sessionCurrent() && errorPresentation !== "inline" && method !== "GET" && method !== "HEAD") window.NMPSharedUi?.dialogs?.reportActionError?.(failure);
            throw failure;
        }
        if (!response.ok) {
            const defaultReasons = {
                403: "Vous ne disposez pas des droits nécessaires pour cette action.",
                409: "Les données ont changé ou une opération est en conflit. Actualisez la fiche avant de réessayer.",
                422: "Les informations saisies ne permettent pas de terminer cette action.",
                423: "La ressource est verrouillée. Réessayez après sa libération.",
            };
            let detail = defaultReasons[response.status] || `${response.status} ${response.statusText}`;
            const fieldErrors = Object.create(null);
            try {
                const body = await response.json();
                const reason = body.detail || body.message;
                if (Array.isArray(reason)) {
                    for (const item of reason) {
                        const name = Array.isArray(item.loc) ? item.loc.filter(key => key !== "body").join(".") : "";
                        if (name && typeof item.msg === "string") fieldErrors[name] = item.msg;
                    }
                    detail = reason.map(item => [item.loc?.filter(key => key !== "body").join("."), item.msg].filter(Boolean).join(" : ")).filter(Boolean).join("\n") || detail;
                } else if (typeof reason === "string" && reason.trim()) {
                    detail = reason;
                }
            } catch (_error) {
            }
            const authFailure = isAuthFailure(response.status, detail, context.token, path);
            const message = authFailure ? SESSION_EXPIRED_MESSAGE : normalizeMessage(detail);
            if (authFailure && sessionCurrent() && typeof context.onAuthFailure === "function") {
                await context.onAuthFailure({ status: response.status, detail, message, path });
            }
            const error = new Error(message);
            error.status = response.status;
            error.isAuthFailure = authFailure;
            error.fieldErrors = fieldErrors;
            if (sessionCurrent() && errorPresentation !== "inline" && (method !== "GET" && method !== "HEAD" || response.status === 423)) {
                window.NMPSharedUi?.dialogs?.reportActionError?.(error);
            }
            throw error;
        }
        if (response.status === 204) {
            return null;
        }
        return response.json();
    }

    window.NMPSharedApi = {
        escapeHtml,
        authHeaders,
        normalizeErrorMessage,
        persistToken,
        requestJson,
    };
})();
