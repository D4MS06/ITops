/* Permanent ITops SVG catalogue. Inter glyphs transposed from its embedded ICONS catalogue.
 * No runtime dependency on the temporary Inter directory; legacy ITops names remain supported. */
(function () {
    const DEFINITIONS = Object.freeze([
    {
        "code": "telemetry",
        "label": "Télémétrie",
        "svg": "<path d='M3 3v18h18M8 16v-5m5 5V5m5 11V8'/>",
        "source": "itops"
    },
    {
        "code": "settings",
        "label": "Parametres",
        "svg": "<path fill=\"currentColor\" stroke=\"none\" fill-rule=\"evenodd\" d=\"M19.43 12.98c.04-.32.07-.65.07-.98s-.03-.66-.08-.98l2.11-1.65a.5.5 0 0 0 .12-.64l-2-3.46a.5.5 0 0 0-.61-.22l-2.49 1c-.52-.4-1.1-.73-1.71-.98l-.38-2.65A.49.49 0 0 0 14 2h-4a.49.49 0 0 0-.49.42l-.38 2.65c-.61.25-1.19.59-1.71.98l-2.49-1a.49.49 0 0 0-.61.22l-2 3.46a.49.49 0 0 0 .12.64l2.11 1.65c-.05.32-.09.66-.09.98s.03.66.08.98l-2.11 1.65a.5.5 0 0 0-.12.64l2 3.46c.12.22.38.3.61.22l2.49-1c.52.4 1.1.73 1.71.98l.38 2.65c.05.24.25.42.49.42h4c.24 0 .45-.18.49-.42l.38-2.65c.61-.25 1.19-.58 1.71-.98l2.49 1c.23.09.49 0 .61-.22l2-3.46a.5.5 0 0 0-.12-.64zM12 15.5a3.5 3.5 0 1 1 0-7 3.5 3.5 0 0 1 0 7z\"/>",
        "source": "itops"
    },
    {
        "code": "grid",
        "label": "Applications",
        "svg": "<rect x=\"3\" y=\"3\" width=\"7\" height=\"7\" rx=\"1.5\"/><rect x=\"14\" y=\"3\" width=\"7\" height=\"7\" rx=\"1.5\"/><rect x=\"3\" y=\"14\" width=\"7\" height=\"7\" rx=\"1.5\"/><rect x=\"14\" y=\"14\" width=\"7\" height=\"7\" rx=\"1.5\"/>",
        "source": "inter"
    },
    {
        "code": "layers",
        "label": "Services",
        "svg": "<path d=\"M12 3l9 5-9 5-9-5 9-5z\"/><path d=\"M3 13l9 5 9-5\"/>",
        "source": "inter"
    },
    {
        "code": "users",
        "label": "Groupe de personnes",
        "svg": "<circle cx=\"9\" cy=\"8\" r=\"3.5\"/><path d=\"M2.5 20c.8-3.5 3.3-5.5 6.5-5.5s5.7 2 6.5 5.5\"/><path d=\"M16 4.6a3.5 3.5 0 0 1 0 6.8M18.2 14.8c1.8.8 2.9 2.5 3.3 5.2\"/>",
        "source": "inter"
    },
    {
        "code": "list",
        "label": "Liste",
        "svg": "<path d=\"M9 6h11M9 12h11M9 18h11\"/><path d=\"M4 6h.01M4 12h.01M4 18h.01\"/>",
        "source": "inter"
    },
    {
        "code": "user",
        "label": "Personne",
        "svg": "<circle cx=\"12\" cy=\"8\" r=\"4\"/><path d=\"M4 21c1-4 4.2-6 8-6s7 2 8 6\"/>",
        "source": "inter"
    },
    {
        "code": "key",
        "label": "Clé et accès",
        "svg": "<circle cx=\"8\" cy=\"15\" r=\"4\"/><path d=\"M11 12l9-9M17 6l3 3M15 8l2 2\"/>",
        "source": "inter"
    },
    {
        "code": "out",
        "label": "Déconnexion",
        "svg": "<path d=\"M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3\"/><path d=\"M10 17l-5-5 5-5M5 12h11\"/>",
        "source": "inter"
    },
    {
        "code": "plus",
        "label": "Ajouter",
        "svg": "<path d=\"M12 5v14M5 12h14\"/>",
        "source": "inter"
    },
    {
        "code": "back",
        "label": "Retour",
        "svg": "<path d=\"M15 5l-7 7 7 7\"/>",
        "source": "inter"
    },
    {
        "code": "chev",
        "label": "Suivant",
        "svg": "<path d=\"M9 5l7 7-7 7\"/>",
        "source": "inter"
    },
    {
        "code": "x",
        "label": "Fermer",
        "svg": "<path d=\"M6 6l12 12M18 6L6 18\"/>",
        "source": "inter"
    },
    {
        "code": "pin",
        "label": "Localisation",
        "svg": "<path d=\"M12 21s-6.5-6.4-6.5-11.2a6.5 6.5 0 0 1 13 0C18.5 14.6 12 21 12 21z\"/><circle cx=\"12\" cy=\"10\" r=\"2.2\"/>",
        "source": "inter"
    },
    {
        "code": "clock",
        "label": "Horloge",
        "svg": "<circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M12 7v5l3 2\"/>",
        "source": "inter"
    },
    {
        "code": "cam",
        "label": "Appareil photo",
        "svg": "<path d=\"M4 8h3l2-3h6l2 3h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z\"/><circle cx=\"12\" cy=\"13\" r=\"3.5\"/>",
        "source": "inter"
    },
    {
        "code": "mic",
        "label": "Microphone",
        "svg": "<rect x=\"9\" y=\"3\" width=\"6\" height=\"11\" rx=\"3\"/><path d=\"M5 11a7 7 0 0 0 14 0M12 18v3\"/>",
        "source": "inter"
    },
    {
        "code": "check",
        "label": "Validation",
        "svg": "<path d=\"M5 12.5l4.5 4.5L19 7.5\"/>",
        "source": "inter"
    },
    {
        "code": "alert",
        "label": "Alerte",
        "svg": "<path d=\"M12 4l9 16H3L12 4z\"/><path d=\"M12 10v4M12 17.5h.01\"/>",
        "source": "inter"
    },
    {
        "code": "play",
        "label": "Démarrer",
        "svg": "<circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M10 9l5 3-5 3V9z\"/>",
        "source": "inter"
    },
    {
        "code": "ban",
        "label": "Interdiction",
        "svg": "<circle cx=\"12\" cy=\"12\" r=\"9\"/><path d=\"M6 6l12 12\"/>",
        "source": "inter"
    },
    {
        "code": "edit",
        "label": "Modifier",
        "svg": "<path d=\"M4 20h4L19 9l-4-4L4 16v4z\"/><path d=\"M13.5 6.5l4 4\"/>",
        "source": "inter"
    },
    {
        "code": "trash",
        "label": "Supprimer",
        "svg": "<path d=\"M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3\"/>",
        "source": "inter"
    },
    {
        "code": "archive",
        "label": "Archive",
        "svg": "<rect x=\"3\" y=\"4\" width=\"18\" height=\"4\" rx=\"1\"/><path d=\"M5 8v11h14V8M10 12h4\"/>",
        "source": "inter"
    },
    {
        "code": "restore",
        "label": "Restaurer",
        "svg": "<path d=\"M4 12a8 8 0 1 0 2.3-5.7L4 8.5\"/><path d=\"M4 4v4.5h4.5\"/>",
        "source": "inter"
    },
    {
        "code": "shield",
        "label": "Protection",
        "svg": "<path d=\"M12 3l8 3v6c0 4.5-3.4 8.2-8 9-4.6-.8-8-4.5-8-9V6l8-3z\"/><path d=\"M8.5 12l2.5 2.5 4.5-5\"/>",
        "source": "inter"
    },
    {
        "code": "bolt",
        "label": "Éclair",
        "svg": "<path d=\"M13 3L5 14h6l-1 7 8-11h-6l1-7z\"/>",
        "source": "inter"
    },
    {
        "code": "cal",
        "label": "Calendrier",
        "svg": "<rect x=\"3\" y=\"5\" width=\"18\" height=\"16\" rx=\"2\"/><path d=\"M3 10h18M8 3v4M16 3v4\"/>",
        "source": "inter"
    },
    {
        "code": "menu",
        "label": "Menu",
        "svg": "<path d=\"M4 7h16M4 12h16M4 17h16\"/>",
        "source": "inter"
    },
    {
        "code": "send",
        "label": "Envoyer",
        "svg": "<path d=\"M21 3L10 14\"/><path d=\"M21 3l-7 18-4-7-7-4 18-7z\"/>",
        "source": "inter"
    },
    {
        "code": "stamp",
        "label": "Approbation",
        "svg": "<path d=\"M9 12l2 2 4-4\"/><circle cx=\"12\" cy=\"12\" r=\"9\"/>",
        "source": "inter"
    },
    {
        "code": "upload",
        "label": "Importer",
        "svg": "<path d=\"M12 16V4M7 9l5-5 5 5\"/><path d=\"M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3\"/>",
        "source": "inter"
    },
    {
        "code": "brief",
        "label": "Dossier professionnel",
        "svg": "<rect x=\"3\" y=\"7\" width=\"18\" height=\"13\" rx=\"2\"/><path d=\"M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2M3 13h18\"/>",
        "source": "inter"
    },
    {
        "code": "left",
        "label": "Gauche",
        "svg": "<path d=\"M15 5l-7 7 7 7\"/>",
        "source": "inter"
    },
    {
        "code": "right",
        "label": "Droite",
        "svg": "<path d=\"M9 5l7 7-7 7\"/>",
        "source": "inter"
    },
    {
        "code": "report",
        "label": "Document",
        "svg": "<path d=\"M7 3h7l5 5v13H7z\"/><path d=\"M14 3v5h5M10 13h6M10 17h6M10 9h2\"/>",
        "source": "inter"
    },
    {
        "code": "mail",
        "label": "Courrier",
        "svg": "<rect x=\"3\" y=\"5\" width=\"18\" height=\"14\" rx=\"2\"/><path d=\"M3 7l9 6 9-6\"/>",
        "source": "inter"
    },
    {
        "code": "print",
        "label": "Imprimante / copieur",
        "svg": "<path d=\"M7 9V3h10v6\"/><rect x=\"3\" y=\"9\" width=\"18\" height=\"8\" rx=\"2\"/><path d=\"M7 14h10v7H7z\"/>",
        "source": "inter"
    },
    {
        "code": "inbox",
        "label": "Réception",
        "svg": "<path d=\"M3 13l3-8h12l3 8v6H3v-6z\"/><path d=\"M3 13h5l1 2h6l1-2h5\"/>",
        "source": "inter"
    },
    {
        "code": "server",
        "label": "Serveur",
        "svg": "<g transform=\"scale(.25)\" stroke-width=\"7.6\"><rect x=\"24\" y=\"14\" width=\"48\" height=\"24\" rx=\"5\"></rect><rect x=\"24\" y=\"48\" width=\"48\" height=\"24\" rx=\"5\"></rect><path d=\"M34 26h14\"></path><path d=\"M34 60h14\"></path><circle cx=\"61\" cy=\"26\" r=\"2\"></circle><circle cx=\"61\" cy=\"60\" r=\"2\"></circle></g>",
        "source": "itops"
    },
    {
        "code": "phone",
        "label": "Telephone",
        "svg": "<g transform=\"scale(.25)\" stroke-width=\"7.6\"><path d=\"M34 17h28a6 6 0 016 6v50a6 6 0 01-6 6H34a6 6 0 01-6-6V23a6 6 0 016-6z\"></path><path d=\"M42 25h12\"></path><path d=\"M44 70h8\"></path></g>",
        "source": "itops"
    },
    {
        "code": "building",
        "label": "Batiment",
        "svg": "<g transform=\"scale(.25)\" stroke-width=\"7.6\"><rect x=\"22\" y=\"18\" width=\"36\" height=\"60\" rx=\"3\"></rect><path d=\"M58 36h16v42\"></path><path d=\"M32 30h4\"></path><path d=\"M44 30h4\"></path><path d=\"M32 44h4\"></path><path d=\"M44 44h4\"></path><path d=\"M32 58h4\"></path><path d=\"M44 58h4\"></path></g>",
        "source": "itops"
    },
    {
        "code": "school",
        "label": "Batiment scolaire",
        "svg": "<g transform=\"scale(.25)\" stroke-width=\"7.6\"><path d=\"M16 78V48h20V34l12-16 12 16v14h20v30\"></path><path d=\"M12 78h72\"></path><circle cx=\"48\" cy=\"42\" r=\"8\"></circle><path d=\"M48 37v5h5\"></path><path d=\"M42 78V62h12v16\"></path><rect x=\"24\" y=\"57\" width=\"7\" height=\"8\"></rect><rect x=\"24\" y=\"69\" width=\"7\" height=\"9\"></rect><rect x=\"65\" y=\"57\" width=\"7\" height=\"8\"></rect><rect x=\"65\" y=\"69\" width=\"7\" height=\"9\"></rect></g>",
        "source": "itops"
    },
    {
        "code": "folder",
        "label": "Dossier",
        "svg": "<g transform=\"scale(.25)\" stroke-width=\"7.6\"><path d=\"M14 30h28l8 10h32v36a6 6 0 01-6 6H20a6 6 0 01-6-6z\"></path><path d=\"M14 40h68\"></path></g>",
        "source": "itops"
    },
    {
        "code": "database",
        "label": "Base",
        "svg": "<g transform=\"scale(.25)\" stroke-width=\"7.6\"><ellipse cx=\"48\" cy=\"24\" rx=\"28\" ry=\"10\"></ellipse><path d=\"M20 24v36c0 6 13 12 28 12s28-6 28-12V24\"></path><path d=\"M20 42c0 6 13 12 28 12s28-6 28-12\"></path></g>",
        "source": "itops"
    },
    {
        "code": "graduation-cap",
        "label": "Ecole",
        "svg": "<g transform=\"scale(.25)\" stroke-width=\"7.6\"><path d=\"M12 40l36-20 36 20-36 20z\"></path><path d=\"M25 47v15c0 9 46 9 46 0V47\"></path><path d=\"M84 40v24\"></path><circle cx=\"84\" cy=\"69\" r=\"3\"></circle></g>",
        "source": "itops"
    },
    {
        "code": "package",
        "label": "Stock",
        "svg": "<g transform=\"scale(.25)\" stroke-width=\"7.6\"><path d=\"M48 14l30 16v36L48 82 18 66V30z\"></path><path d=\"M18 30l30 16 30-16\"></path><path d=\"M48 46v36\"></path></g>",
        "source": "itops"
    },
    {
        "code": "shopping-cart",
        "label": "Achats / commandes",
        "svg": "<g transform=\"scale(.25)\" stroke-width=\"7.6\"><path d=\"M16 20h10l8 42h36l8-28H30\"></path><circle cx=\"40\" cy=\"76\" r=\"5\"></circle><circle cx=\"68\" cy=\"76\" r=\"5\"></circle></g>",
        "source": "itops"
    },
    {
        "code": "factory",
        "label": "Fournisseur",
        "svg": "<g transform=\"scale(.25)\" stroke-width=\"7.6\"><path d=\"M14 78V48l18-12v12l18-12v12l18-12v42\"></path><path d=\"M14 78h54\"></path><path d=\"M20 48V16h12v24\"></path><path d=\"M54 48V10h12v26\"></path><path d=\"M26 16h-4\"></path><path d=\"M60 10h-4\"></path><path d=\"M44 78V66h10v12\"></path></g>",
        "source": "itops"
    },
    {
        "code": "truck",
        "label": "Vehicule",
        "svg": "<g transform=\"scale(.25)\" stroke-width=\"7.6\"><path d=\"M20 58l8-22h40l8 22\"></path><rect x=\"18\" y=\"50\" width=\"60\" height=\"18\" rx=\"6\"></rect><circle cx=\"32\" cy=\"70\" r=\"6\"></circle><circle cx=\"64\" cy=\"70\" r=\"6\"></circle><path d=\"M34 36l-4 14\"></path><path d=\"M62 36l4 14\"></path></g>",
        "source": "itops"
    },
    {
        "code": "home",
        "label": "Accueil",
        "svg": "<path d=\"m3 10 9-7 9 7v10H3z\"/><path d=\"M9 20v-7h6v7\"/>",
        "source": "itops"
    },
    {
        "code": "monitor",
        "label": "Supervision",
        "svg": "<rect x=\"3\" y=\"4\" width=\"18\" height=\"14\" rx=\"2\"/><path d=\"m5 11 4 0 2-4 3 8 2-4h3M9 21h6\"/>",
        "source": "itops"
    },
    {
        "code": "ssh-terminal",
        "label": "Terminal SSH",
        "svg": "<rect x='2' y='3' width='20' height='18' rx='3'/><path d='m6 8 4 4-4 4m7 0h5'/>",
        "source": "itops"
    },
    {
        "code": "screen",
        "label": "Ecran / prise en main",
        "svg": "<rect x=\"3\" y=\"3\" width=\"18\" height=\"13\" rx=\"2\"/><path d=\"M12 16v5M7 21h10\"/>",
        "source": "itops"
    },
    {
        "code": "network",
        "label": "Réseau",
        "svg": "<rect x=\"8\" y=\"2\" width=\"8\" height=\"6\" rx=\"1\"/><path d=\"M12 8v5M5 17v-4h14v4\"/><rect x=\"2\" y=\"17\" width=\"6\" height=\"5\" rx=\"1\"/><rect x=\"16\" y=\"17\" width=\"6\" height=\"5\" rx=\"1\"/>",
        "source": "itops"
    }
].map(Object.freeze));
    const aliases = Object.freeze({copier:"print",app:"grid","electronic-news":"report","school-building":"school",graduate:"graduation-cap",stock:"package",cart:"shopping-cart",contract:"report",supplier:"factory",vehicle:"truck",module:"grid",monitoring:"monitor"});
    const byCode = new Map(DEFINITIONS.map(item => [item.code,item]));
    const defaults = Object.freeze({monitoring:"monitor",network_equipment:"network",directory_agents:"users",directory_services:"layers",service_emails:"mail",utilisateurs:"users",services:"layers",emails:"mail"});
    const defaultColors = Object.freeze({directory_agents:"#2563eb",utilisateurs:"#2563eb"});
    const escape = value => window.NMPSharedApi.escapeHtml(String(value ?? ""));
    function canonical(value) {
        const code = String(value || "").trim().toLowerCase();
        return byCode.has(code) ? code : Object.hasOwn(aliases, code) ? aliases[code] : "";
    }
    function normalize(value) {
        const code = String(value || "").trim().toLowerCase();
        return canonical(code) ? code : "";
    }
    function color(value, fallback = "") {
        const raw = String(value || "").trim();
        return /^#[\da-f]{6}$/i.test(raw) ? raw.toLowerCase() : fallback;
    }
    function luminance(value) {
        const hex = color(value, "#64748b").slice(1);
        const channels = [0,2,4].map(index => parseInt(hex.slice(index,index+2),16)/255)
            .map(channel => channel <= .04045 ? channel/12.92 : ((channel+.055)/1.055)**2.4);
        return channels.reduce((sum,channel,index)=>sum+channel*[.2126,.7152,.0722][index],0);
    }
    function foreground(value) {
        const light = (1.05)/(luminance(value)+.05);
        const dark = (luminance(value)+.05)/.05;
        return light >= dark ? "#ffffff" : "#000000";
    }
    function moduleIdentity(row = {}) {
        const code = String(row.code || "").trim().toLowerCase();
        const serviceCode = String(row.service_code || "").trim().toLowerCase();
        const lookup = (map, key) => Object.hasOwn(map, key) ? map[key] : "";
        return {icon:canonical(row.icon) || lookup(defaults,code) || lookup(defaults,serviceCode) || "grid",color:color(row.color,lookup(defaultColors,code) || lookup(defaultColors,serviceCode))};
    }
    // Action-only symbols do not belong in the module identity picker.
    const actionPaths = Object.freeze({
        copy:"M9 9h12v12H9z M5 15H3V3h12v2",
        eye:"M2 12Q12 -3 22 12Q12 27 2 12Z M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
        download:"M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
        refresh:"M20 5v6h-6M4 19v-6h6M20 11a8 8 0 0 0-14-4M4 13a8 8 0 0 0 14 4",
        stop:"M5 5h14v14H5Z",
        minus:"M5 12h14",
        power:"M12 2v10M6.5 5.5a9 9 0 1 0 11 0",
        up:"M12 20V4m-7 7 7-7 7 7",
        down:"M12 4v16m-7-7 7 7 7-7",
        web:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2q-9 10 0 20 9-10 0-20",
        teamviewer:"M3 4h18v16H3z M6 12h12m-9-3-3 3 3 3m6-6 3 3-3 3",
    });
    const actionNames = Object.freeze({
        add:"plus", delete:"trash", "reveal-password":"eye", open:"out", close:"x", cancel:"x",
        save:"check", run:"play", import:"upload", export:"download", ssh:"ssh-terminal", remote_desktop:"screen",
    });
    function action(value) {
        const name = String(value || "").trim().toLowerCase();
        const code = Object.hasOwn(actionNames,name) ? actionNames[name] : name;
        return Object.hasOwn(actionPaths,code)
            ? renderSvg(code, `<path d="${actionPaths[code]}"/>`, {}) : markup(code);
    }
    function markup(value, options = {}) {
        const code = canonical(value);
        const item = byCode.get(code);
        return item ? renderSvg(code,item.svg,options) : "";
    }
    function renderSvg(code,svg,options) {
        return `<svg class="shared-icon${options.className ? ` ${escape(options.className)}` : ""}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false" data-icon="${escape(code)}">${svg}</svg>`;
    }
    function mark(identity = {}, options = {}) {
        const accent = color(identity.color);
        const styles = accent ? ` style="--module-color:${accent};--module-ink:${foreground(accent)}"` : "";
        return `<span class="shared-module-mark${accent ? " has-custom-color" : ""}${options.className ? ` ${escape(options.className)}` : ""}"${styles} aria-hidden="true">${markup(identity.icon || "grid")}</span>`;
    }
    window.NMPSharedIcons = Object.freeze({list:()=>DEFINITIONS,get:value=>byCode.get(canonical(value)) || null,canonical,normalize,color,foreground,moduleIdentity,markup,mark,action});
})();
