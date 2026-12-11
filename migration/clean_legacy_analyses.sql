-- Destructive: back up the database and stop application writers before running.
-- Keep these inclusive bounds aligned with crit_app_v2.game_data.stats.STAT_INPUTS.
BEGIN IMMEDIATE;

CREATE TEMP TABLE invalid_player_analyses AS
SELECT analysis_id
FROM report
WHERE main_stat_pre_bonus NOT BETWEEN 3000 AND 6700
   OR determination NOT BETWEEN 380 AND 5000
   OR speed NOT BETWEEN 380 AND 5000
   OR critical_hit NOT BETWEEN 380 AND 5000
   OR direct_hit NOT BETWEEN 380 AND 5000
   OR weapon_damage NOT BETWEEN 50 AND 250
   OR (
       job IN ('Paladin', 'Warrior', 'DarkKnight', 'Gunbreaker')
       AND (secondary_stat_pre_bonus IS NULL
            OR secondary_stat_pre_bonus NOT BETWEEN 380 AND 5000)
   );

SELECT 'Invalid player analyses to delete' AS operation, COUNT(*) AS count
FROM invalid_player_analyses;
SELECT analysis_id FROM invalid_player_analyses ORDER BY analysis_id;

DELETE FROM access
WHERE analysis_id IN (SELECT analysis_id FROM invalid_player_analyses);
DELETE FROM creation_player_analysis
WHERE analysis_id IN (SELECT analysis_id FROM invalid_player_analyses);
DELETE FROM report
WHERE analysis_id IN (SELECT analysis_id FROM invalid_player_analyses);

CREATE TEMP TABLE agreed_player_kill_times AS
SELECT report_id, fight_id, MIN(kill_time) AS kill_time
FROM encounter
WHERE job != 'LimitBreak' AND role != 'Limit Break'
GROUP BY report_id, fight_id
HAVING MIN(kill_time) = MAX(kill_time);

SELECT 'Limit Break kill times to repair' AS operation, COUNT(*) AS count
FROM encounter AS lb
JOIN agreed_player_kill_times AS players
  ON players.report_id = lb.report_id AND players.fight_id = lb.fight_id
WHERE lb.job = 'LimitBreak' AND lb.role = 'Limit Break'
  AND lb.kill_time != players.kill_time;

SELECT 'WARNING: no unanimous playable-player kill time' AS warning,
       lb.report_id, lb.fight_id
FROM encounter AS lb
WHERE lb.job = 'LimitBreak' AND lb.role = 'Limit Break'
  AND NOT EXISTS (
      SELECT 1 FROM agreed_player_kill_times AS players
      WHERE players.report_id = lb.report_id AND players.fight_id = lb.fight_id
  );

UPDATE encounter AS lb
SET kill_time = (
    SELECT players.kill_time
    FROM agreed_player_kill_times AS players
    WHERE players.report_id = lb.report_id AND players.fight_id = lb.fight_id
)
WHERE lb.job = 'LimitBreak' AND lb.role = 'Limit Break'
  AND EXISTS (
      SELECT 1 FROM agreed_player_kill_times AS players
      WHERE players.report_id = lb.report_id AND players.fight_id = lb.fight_id
        AND lb.kill_time != players.kill_time
  );

DROP TABLE agreed_player_kill_times;
DROP TABLE invalid_player_analyses;
COMMIT;
