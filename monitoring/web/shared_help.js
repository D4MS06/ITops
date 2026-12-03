(function () {
    window.NMPSharedHelpReady = window.NMPSharedApi.requestJson("/ui/auth-config", {errorPresentation:"inline"})
        .then(async config => {
            window.NMPSharedUi.applyThemeConfig(config);
            await window.NMPSharedUi.theme.restorePreference();
        })
        .catch(() => window.NMPSharedUi.applyThemeConfig(null));
}());
