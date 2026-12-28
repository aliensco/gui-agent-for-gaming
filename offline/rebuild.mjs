import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import assert from "node:assert/strict";
process.chdir(fileURLToPath(new URL("./local/", import.meta.url)));
const modules = "node_modules/@aue";
fs.mkdirSync(modules, { recursive: true });
for (const name of ["math", "schema", "sim", "content", "spine", "data"]) {
  const link = modules + "/" + name,
    target = path.resolve("aue/packages", name);
  if (!fs.existsSync(link)) fs.symlinkSync(target, link, "junction");
  assert.equal(fs.realpathSync(link), fs.realpathSync(target));
}
const { extractLevel } = await import("./local/aue/packages/data/src/level.js");
const { extractTiles } = await import(
  "./local/aue/packages/data/src/skeleton-world.js"
);
const { OFFICIAL_SOURCE, matchContent } = await import(
  "./local/aue/packages/content/src/index.js"
);
const { createWorld, step, deployProblem } = await import(
  "./local/aue/packages/sim/src/index.js"
);
const root = "game/zh_CN/gamedata/",
  out = "catalog/",
  read = (p) => JSON.parse(fs.readFileSync(root + p + ".json", "utf8")),
  save = (p, v) => {
    fs.mkdirSync(path.dirname(out + p), { recursive: true });
    fs.writeFileSync(out + p, JSON.stringify(v));
  };
const tables = {
  enemyDb: read("levels/enemydata/enemy_database"),
  handbook: read("excel/enemy_handbook_table"),
  charTable: read("excel/character_table"),
  coop: read("battle/cooperate_battle_table"),
  commit: "947d8064edd40d0b0174d6cb87525d5153944d84",
};
const activity = read("excel/activity_table"),
  stages = read("excel/stage_table").stages,
  index = {},
  records = [];
for (const s of Object.values(stages))
  if (s.levelId)
    (index[s.levelId.toLowerCase()] ??= []).push({
      id: s.stageId,
      code: s.code,
      name: s.name,
      type: s.stageType,
    });
const files = fs
  .readdirSync(root + "levels", { recursive: true })
  .map((f) => f.split(path.sep).join("/"))
  .filter((f) => /\/level_.*\.json$/.test(f))
  .sort();
for (const file of files) {
  const key = file.slice(0, -5),
    id = path.basename(key).slice(6),
    aliases = index[key] ?? [],
    stage = stages[aliases[0]?.id] ?? stages[id],
    row = { key, id, aliases, phase: "read" };
  records.push(row);
  try {
    const level = read("levels/" + key);
    if (!level.mapData) {
      row.phase = "no_map";
      row.fields = Object.keys(level).slice(0, 10);
      continue;
    }
    row.phase = "map";
    const m = extractTiles(level.mapData);
    row.width = m.width;
    row.height = m.height;
    save("maps/" + file, m);
    row.phase = "extract";
    let missions, cupEvent;
    for (const a of Object.values(activity.activity.MULTIPLAY_V3 ?? {})) {
      const ids = a.mapDataDict?.[id]?.missionIdList;
      if (ids) {
        missions = ids
          .map((m) => a.targetMissionDataDict[m])
          .toSorted((x, y) => x.sortId - y.sortId);
        break;
      }
    }
    for (const [act, a] of Object.entries(
      activity.activity.ACT_FOOTBALL ?? {},
    )) {
      if (a.stageAdditionDataMap?.[stage?.stageId]) {
        cupEvent = {
          stage: a.stageAdditionDataMap[stage.stageId],
          stages: Object.values(a.stageAdditionDataMap),
          relics: Object.entries(activity.trapRuneDataDict ?? {})
            .filter(([k]) => k.startsWith(act + "_relic_"))
            .map(([, v]) => v),
        };
        break;
      }
    }
    const raw = extractLevel({
      ...tables,
      id,
      level,
      stage,
      missions,
      cupEvent,
    });
    save("levels/" + file, raw);
    row.waves = raw.level.waves.length;
    row.phase = "load";
    const c = await matchContent(
      { level: id, difficulty: "NORMAL", seed: 1, decks: [[]] },
      { source: { ...OFFICIAL_SOURCE, levels: { [id]: raw } } },
    );
    row.uncovered = c.level.uncovered ?? [];
    row.phase = "world";
    const w = createWorld(c, { seed: 1, players: 1 });
    row.phase = "step";
    for (let i = 0; i < 30 && w.result < 0; i++) step(w, c);
    row.frames = w.frame;
    row.phase = "ok";
  } catch (e) {
    row.error = e.message;
  }
  if (records.length % 500 === 0) console.log(records.length);
}
save("index.json", records);
save("stage-aliases.json", index);
console.log(
  Object.fromEntries(
    Object.entries(Object.groupBy(records, (r) => r.phase)).map(([p, g]) => [
      p,
      g.length,
    ]),
  ),
);
const expected = (name) =>
  JSON.parse(fs.readFileSync("../catalog/" + name + ".json", "utf8"));
const all = expected("catalog");
assert.deepEqual(
  records.map((r) => r.key),
  all.filter((r) => !["maa", "missing"].includes(r.phase)).map((r) => r.key),
);
for (const r of all) {
  if (r.phase === "maa") {
    const file =
      "maa/resource/Arknights-Tile-Pos/" +
      r.aliases[0].id +
      "-" +
      r.key.replaceAll("/", "-") +
      ".json";
    const d = JSON.parse(fs.readFileSync(file));
    assert.equal(d.levelId.toLowerCase(), r.key);
    save("maa/" + r.key + ".json", d);
    save(r.map_file, {
      width: d.width,
      height: d.height,
      tiles: d.tiles
        .slice()
        .reverse()
        .map((row) =>
          row.map((t) => ({
            key: t.tileKey,
            height: t.heightType,
            buildable: t.buildableType,
            passable: null,
            side: null,
          })),
        ),
    });
  }
  if (r.phase === "map" && r.map_file) {
    const m = read("levels/" + r.key).mapData;
    save(r.map_file, {
      width: r.width,
      height: r.height,
      tiles: m.map
        .slice()
        .reverse()
        .map((row) =>
          row.map((v) => {
            const t = m.tiles[v];
            return {
              key: t.tileKey,
              height: t.heightType,
              buildable: t.buildableType,
              passable: t.passableMask,
              side: t.playerSideMask ?? null,
            };
          }),
        ),
    });
  }
}
const decks = [
  ["char_123_fang", "char_124_kroos"].map((id) => ({
    id,
    build: {
      elite: 1,
      level: 55,
      potential: 1,
      trust: 100,
      skill: 0,
      skillLevel: 7,
    },
  })),
];
async function run(raw, place) {
  const level = raw.level.id;
  const c = await matchContent(
    { level, difficulty: "NORMAL", seed: 1, decks },
    { source: { ...OFFICIAL_SOURCE, levels: { [level]: raw } } },
  );
  const w = createWorld(c, { seed: 1, players: 1 }),
    placed = [];
  while (w.frame < 9000 && w.result === -1) {
    let cmd;
    if (place && w.frame % 30 === 0 && w.frame < 1500)
      outer: for (const op of c.decks[0].slice(0, 2)) {
        if (placed.some((x) => x.op === op)) continue;
        for (let row = 0; row < c.level.height; row++)
          for (let col = 0; col < c.level.width; col++) {
            const action = { type: "deploy", op, row, col, dir: 0 };
            if (!deployProblem(w, c, 0, action)) {
              cmd = action;
              break outer;
            }
          }
      }
    step(w, c, cmd ? [[0, cmd]] : []);
    if (cmd && w.units.some((u) => u.key === cmd.op))
      placed.push({ ...cmd, frame: w.frame });
  }
  return {
    frames: w.frame,
    result: w.result,
    ...(place ? { placed } : { life: w.players[0].life }),
  };
}
const idle = {},
  deploy = {},
  pool = {};
for (const r of records.filter(
  (r) => r.phase === "ok" && r.frames === 30 && !r.uncovered.length,
)) {
  const raw = JSON.parse(fs.readFileSync(out + "levels/" + r.key + ".json"));
  try {
    idle[r.key] = await run(raw, false);
  } catch (e) {
    idle[r.key] = { error: e.message };
  }
  if (idle[r.key].result !== 0) continue;
  try {
    deploy[r.key] = await run(raw, true);
  } catch (e) {
    deploy[r.key] = { error: e.message };
  }
  if (deploy[r.key].placed?.length && deploy[r.key].result !== -1) {
    assert(!Object.hasOwn(pool, r.id));
    pool[r.id] = raw;
  }
}
save("idle.json", idle);
save("deploy.json", deploy);
assert.deepEqual(idle, expected("idle"));
assert.deepEqual(deploy, expected("deploy"));
assert.deepEqual(Object.keys(pool).sort(), expected("candidate-ids"));
save("candidates.json", pool);
console.log(
  "Verified",
  Object.keys(pool).length,
  "candidates in local/catalog/candidates.json",
);
