"""Mantine presentation of completed party results."""

import dash_mantine_components as dmc
from dash import dcc

from crit_app.figures.party import (
    make_kill_time_graph,
    make_party_rotation_pdf_figure,
)
from crit_app.game_data import JOB_SPECS
from crit_app.party_analysis.persistence.load import SavedPartyAnalysis
from crit_app.ui.fflogs_encounter import encounter_title, phase_select_state
from crit_app.ui.player_results import rotation_percentile_text


def party_result_card(saved: SavedPartyAnalysis) -> dmc.Paper:
    """Render a completed party's summary, charts and player selector.

    Parameters
    ----------
    saved
        Current saved party and linked player analysis IDs.

    Returns
    -------
    dmc.Paper
        Party results with an individually loaded player breakdown.
    """
    result = saved.result
    analysis_id = saved.prior.party_analysis_id
    if result is None or analysis_id is None:
        raise ValueError("Party results are unavailable.")
    encounter = saved.prepared.encounter
    phase_options, _, _ = phase_select_state(encounter)
    phase_label = next(
        option["label"]
        for option in phase_options
        if option["value"] == str(saved.prepared.phase_id)
    )
    options = [
        {
            "label": f"{JOB_SPECS[entry.player.job].display_name} · {entry.player.player_name}",
            "value": saved.prior.players[entry.player.player_id].analysis_id,
        }
        for entry in saved.prepared.players
    ]
    return dmc.Paper(
        dmc.Stack(
            [
                dmc.Group(
                    [
                        dmc.Title("Party Crit RNG Results", order=2),
                        dmc.CopyButton(
                            "Copy analysis link",
                            id={"type": "analysis-copy", "analysis_id": analysis_id},
                            value="",
                            disabled=True,
                            copiedChildren="Copied",
                            buttonProps={"variant": "default", "size": "xs"},
                        ),
                    ],
                    justify="space-between",
                ),
                dmc.Title(f"{encounter_title(encounter)} · {phase_label}", order=3),
                dmc.Text(rotation_percentile_text(result.percentile)),
                dmc.Group(
                    [
                        dmc.Stack(
                            [
                                dmc.Text("Party DPS", c="dimmed", size="sm"),
                                dmc.Title(
                                    f"{result.observed_damage / result.active_dps_time:,.0f}",
                                    order=3,
                                ),
                            ],
                            gap=0,
                        ),
                        dmc.Stack(
                            [
                                dmc.Text("Crit RNG percentile", c="dimmed", size="sm"),
                                dmc.Title(f"{result.percentile:.1%}", order=3),
                            ],
                            gap=0,
                        ),
                    ],
                    gap="xl",
                ),
                dcc.Graph(
                    id="party-rotation-dps-graph",
                    figure=make_party_rotation_pdf_figure(result),
                    config={"displaylogo": False},
                ),
                *(
                    [
                        dmc.Divider(),
                        dmc.Title("Kill Time Analysis", order=3),
                        dmc.Text(
                            "Chance of dealing at least the observed total damage by each kill time, assuming the same rotation up to that point. Probabilities are shown on a logarithmic scale.",
                            size="sm",
                        ),
                        dcc.Graph(
                            id="party-kill-time-graph",
                            figure=make_kill_time_graph(result),
                            config={"displaylogo": False},
                        ),
                    ]
                    if result.kill and result.kill_probabilities
                    else []
                ),
                dmc.Divider(),
                dmc.Title("Player Analysis Breakdown", order=3),
                dmc.Group(
                    [
                        dmc.Select(
                            id={
                                "type": "party-result-player",
                                "analysis_id": analysis_id,
                            },
                            label="Party member",
                            data=options,
                            value=options[0]["value"],
                            allowDeselect=False,
                            w={"base": "100%", "sm": 320},
                        ),
                        dmc.Anchor(
                            "Open player analysis",
                            id={
                                "type": "party-member-link",
                                "analysis_id": analysis_id,
                            },
                            href=f"/analysis/{options[0]['value']}",
                            target="_blank",
                            anchorProps={"rel": "noopener noreferrer"},
                            size="sm",
                        ),
                    ],
                    align="flex-end",
                ),
                dcc.Loading(
                    dmc.Box(
                        id={"type": "party-member-results", "analysis_id": analysis_id}
                    )
                ),
            ],
            gap="md",
        ),
        withBorder=True,
        shadow="sm",
        radius="md",
        p="xl",
    )
