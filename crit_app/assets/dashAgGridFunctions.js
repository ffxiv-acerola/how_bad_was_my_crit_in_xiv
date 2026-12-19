var dagfuncs = (window.dashAgGridFunctions = window.dashAgGridFunctions || {});

dagfuncs.compareHistoryPlayers = (_a, _b, nodeA, nodeB) =>
    nodeA.data.player.localeCompare(nodeB.data.player);

dagfuncs.mantineQuartz = (theme, agGrid) =>
    theme
        .withPart(agGrid.createPart(agGrid.colorSchemeVariable))
        .withParams({
            backgroundColor: "var(--mantine-color-body)",
            foregroundColor: "var(--mantine-color-text)",
            accentColor: "var(--mantine-primary-color-filled)",
            borderColor: "var(--mantine-color-default-border)",
            headerBackgroundColor: "var(--mantine-color-default)",
            headerTextColor: "var(--mantine-color-text)",
        });

(() => {
    const root = document.documentElement;

    const syncAgGridMode = () => {
        const mantineScheme =
            root.getAttribute("data-mantine-color-scheme") ??
            root.querySelector("[data-mantine-color-scheme]")?.getAttribute(
                "data-mantine-color-scheme",
            );

        if (mantineScheme === "light" || mantineScheme === "dark") {
            root.setAttribute("data-ag-theme-mode", mantineScheme);
        }
    };

    new MutationObserver(syncAgGridMode).observe(root, {
        attributes: true,
        attributeFilter: ["data-mantine-color-scheme"],
        subtree: true,
    });
    syncAgGridMode();
})();
