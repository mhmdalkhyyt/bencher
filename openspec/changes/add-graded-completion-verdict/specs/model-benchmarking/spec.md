# Spec Delta

## ADDED Requirements

### Requirement: Rank by Evidence Grade
`bencher best` and `bencher leaderboard` SHALL accept `--min-grade strong|medium|weak|none` (default `strong`), score only task attempts whose evidence grade is at least that grade, and show per model the number of attempts at each grade. When no attempt reaches the requested grade, they SHALL use the next lower grade that has attempts and print a notice naming the grade used.

#### Scenario: Headline on strong evidence
- **WHEN** model A completed 3 of 4 strongly graded cases and model B completed 4 of 4 cases graded only medium
- **THEN** `bencher leaderboard` ranks only A by default and lists B's 4 medium attempts in its grade counts

#### Scenario: No strong cases yet
- **WHEN** no attempt has grade `strong` and some have grade `medium`
- **THEN** ranking uses `medium` attempts and prints `No strongly graded cases yet; ranking on medium evidence.`

#### Scenario: Similarity shown, not scored
- **WHEN** replay attempts carry `similarity`
- **THEN** the leaderboard shows the median `lines_jaccard` per model and the composite score is unchanged by it
