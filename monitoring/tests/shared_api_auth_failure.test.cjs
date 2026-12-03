const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

test("un 401 d'une autre ressource ne ferme pas la session ITops", async () => {
    let detail = "Jeton d'accès manquant.";
    let authFailures = 0;
    const window = {};
    const source = fs.readFileSync(path.join(__dirname, "..", "web", "shared_api.js"), "utf8");
    vm.runInNewContext(source, {
        window,
        fetch: async () => ({
            ok: false,
            status: 401,
            statusText: "Unauthorized",
            json: async () => ({ detail }),
        }),
    });
    const context = {
        token: "session",
        onAuthFailure: () => { authFailures++; },
    };

    await assert.rejects(window.NMPSharedApi.requestJson("/device/access", {}, context), (error) => error.isAuthFailure === false);
    assert.equal(authFailures, 0);

    detail = "Identifiants invalides.";
    await assert.rejects(window.NMPSharedApi.requestJson("/auth/login", {}, context), (error) => error.isAuthFailure === false);
    assert.equal(authFailures, 0);

    detail = "Session invalide ou expiree.";
    await assert.rejects(window.NMPSharedApi.requestJson("/devices", {}, context), (error) => error.isAuthFailure === true);
    assert.equal(authFailures, 1);

    detail = "Unauthorized";
    await assert.rejects(window.NMPSharedApi.requestJson("/auth/me", {}, context), (error) =>
        error.isAuthFailure === true && error.message === "Session expirée. Veuillez vous reconnecter.");
    assert.equal(authFailures, 2);
});

test("les messages de session techniques sont remplacés sans masquer les erreurs d'identifiants", () => {
    const window = {};
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/shared_api.js'), 'utf8'), {window});
    const normalize = window.NMPSharedApi.normalizeErrorMessage;
    for (const detail of ['Jeton Bearer manquant.', 'Jeton Bearer vide.', 'Missing bearer token',
        'Empty bearer token', 'Invalid or expired session', 'Session invalide ou expiree.', 'Session invalide ou expirée.']) {
        assert.equal(normalize(detail), 'Session expirée. Veuillez vous reconnecter.');
    }
    assert.equal(normalize('Invalid credentials'), 'Identifiants invalides.');
    assert.equal(normalize('Mot de passe de session invalide.'), 'Mot de passe de session invalide.');
    assert.equal(normalize('Accès refusé.'), 'Accès refusé.');
});

test("un jeton absent affiche la reconnexion en conservant la politique de session existante", async () => {
    let authFailures = 0;
    const window = {};
    vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../web/shared_api.js'), 'utf8'), {
        window,
        fetch:async()=>({ok:false,status:401,json:async()=>({detail:'Jeton Bearer manquant.'})}),
    });
    for (const token of ['', 'session']) {
        await assert.rejects(window.NMPSharedApi.requestJson('/devices', {}, {
            token,onAuthFailure:()=>authFailures++,
        }), error=>error.message==='Session expirée. Veuillez vous reconnecter.' && error.isAuthFailure===Boolean(token));
    }
    assert.equal(authFailures, 1);
});
