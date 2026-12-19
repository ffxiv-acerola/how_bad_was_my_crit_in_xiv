var dagcomponentfuncs = (window.dashAgGridComponentFunctions = window.dashAgGridComponentFunctions || {});

dagcomponentfuncs.HistoryPlayers = function (props) {
    const expanded = Boolean(props.data.expanded);
    const [pending, setPending] = React.useState(false);
    React.useEffect(() => setPending(false), [props.data.rowId, expanded]);

    if (!props.data.party) {
        return props.value;
    }

    const members = props.data.members;
    const label = pending && !expanded
        ? "Loading players…"
        : members ? `${members.length} players` : props.data.player;
    const toggle = (event) => {
        event.stopPropagation();
        setPending(true);
        window.dash_clientside.set_props("history-party-event", {
            data: {colId: "player", rowId: props.node.id, value: !expanded, timestamp: Date.now()},
        });
    };

    return React.createElement(
        "div",
        {className: "history-party-players"},
        React.createElement(
            "button",
            {type: "button", className: "history-party-toggle", onClick: toggle, "aria-expanded": expanded, "aria-busy": pending, disabled: pending},
            React.createElement("span", {"aria-hidden": true}, expanded ? "▾" : "▸"),
            label,
        ),
        expanded && (members
            ? React.createElement(
                "ul",
                {className: "history-party-members"},
                members.map((member) => React.createElement(
                    "li",
                    {key: member.id},
                    React.createElement("span", {className: "history-member-job", title: member.jobName, role: "img", "aria-label": member.jobName}, member.job),
                    React.createElement("a", {href: member.href, className: "history-member-link"}, member.player),
                    React.createElement("span", {className: "history-member-percentile"}, member.percentile == null ? "—" : `${Math.round(member.percentile * 100)}%`),
                )),
            )
            : React.createElement("div", {className: "history-party-error", role: "status"}, props.data.memberError)),
    );
};
