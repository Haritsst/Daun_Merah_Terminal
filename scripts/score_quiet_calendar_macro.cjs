'use strict';

// Reuse the project's growth/inflation scoring on a local historical snapshot.
const fs = require('node:fs');
const { buildMacroPillarScores } = require('../api/_macro_surprise');

const rows = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
if (!rows.length || rows.some(row => !Number.isFinite(row.time_ms))) {
  throw Error('Expected a normalized macro history with release timestamps');
}
const cutoffs = JSON.parse(fs.readFileSync(0, 'utf8'));
const scores = {};
for (const [week, cutoff] of Object.entries(cutoffs)) {
  const asOfMs = Date.parse(cutoff) - 1;
  if (!Number.isFinite(asOfMs)) throw Error('Invalid cutoff for ' + week);
  const prior = rows.filter(row => row.time_ms <= asOfMs);
  const { currencies } = buildMacroPillarScores(prior, { asOfMs });
  scores[week] = Object.fromEntries(Object.entries(currencies).map(([currency, { growth, inflation }]) => [
    currency,
    {
      growth: growth.family_count >= 2 ? growth.score : null,
      inflation: inflation.family_count >= 1 ? inflation.score : null,
      growth_families: growth.family_count,
      inflation_families: inflation.family_count,
    },
  ]));
}
process.stdout.write(JSON.stringify(scores));
