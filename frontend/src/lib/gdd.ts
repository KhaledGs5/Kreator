import type { DesignDocument } from "../api/types";

export const GDD_SECTIONS: Record<string, string> = {
  gameplay: "Gameplay",
  progression: "Progression",
  narrative: "Story & World",
  art_audio: "Art & Audio",
  technical: "Technical Plan",
};

const list = (items: string[] = []) => items.map((i) => `- ${i}`).join("\n");
const named = (items: { name: string; description: string }[] = []) =>
  items.map((i) => `- **${i.name}**: ${i.description}`).join("\n");

/** Render a GDD as Markdown for download or sharing. */
export function gddToMarkdown(doc: DesignDocument): string {
  const { concept, sections: s, review } = doc.content;
  const parts = [
    `# ${concept.title}`,
    `_${concept.tagline}_`,
    concept.pitch,
    `**Perspective:** ${concept.perspective}  \n**Audience:** ${concept.target_audience}  \n**Core fantasy:** ${concept.core_fantasy}  \n**Setting:** ${concept.setting}  \n**Hook:** ${concept.unique_hook}`,
    `## Design pillars\n${list(concept.design_pillars)}`,
    `## Gameplay\n### Core loop\n${s.gameplay.core_loop.map((step, i) => `${i + 1}. ${step}`).join("\n")}`,
    `### Mechanics\n${named(s.gameplay.mechanics)}`,
    `### Controls\n| Action | Input |\n|---|---|\n${s.gameplay.controls.map((c) => `| ${c.action} | ${c.input} |`).join("\n")}`,
    `### Player abilities\n${list(s.gameplay.player_abilities)}`,
    `## Progression\n**Session:** ${s.progression.session_structure}\n\n**Difficulty:** ${s.progression.difficulty_curve}`,
    `### Systems\n${named(s.progression.progression_systems)}`,
    `### Economy\n| Resource | Source | Use |\n|---|---|---|\n${s.progression.economy.map((e) => `| ${e.resource} | ${e.source} | ${e.use} |`).join("\n")}`,
    `**Win:** ${s.progression.win_condition}  \n**Lose:** ${s.progression.lose_condition}`,
    `## Story & World\n${s.narrative.story_premise}\n\n**Tone:** ${s.narrative.tone}`,
    `### Characters\n${s.narrative.key_characters.map((c) => `- **${c.name}** (${c.role}): ${c.description}`).join("\n")}`,
    `### Enemies\n${s.narrative.enemies.map((e) => `- **${e.name}** [${e.threat}]: ${e.behavior}`).join("\n")}`,
    `### Locations\n${named(s.narrative.locations)}`,
    `## Art & Audio\n**Art style:** ${s.art_audio.art_style}\n\n**UI:** ${s.art_audio.ui_style}\n\n**Music:** ${s.art_audio.music}`,
    `### Palette\n${list(s.art_audio.color_palette)}`,
    `### References\n${list(s.art_audio.visual_references)}`,
    `### Sound effects\n${list(s.art_audio.sound_effects)}`,
    `## Technical Plan\n${s.technical.engine_notes}`,
    `### Scenes\n${s.technical.scenes.map((sc) => `- **${sc.name}**: ${sc.purpose}`).join("\n")}`,
    `### Core systems\n${named(s.technical.core_systems)}`,
    `### MVP scope\n${s.technical.mvp_scope.map((m) => `- [ ] ${m}`).join("\n")}`,
    `### Stretch goals\n${list(s.technical.stretch_goals)}`,
    `### Risks\n${list(s.technical.risks)}`,
    `## Review (${review.score}/10)\n${review.summary}`,
  ];
  return parts.filter(Boolean).join("\n\n") + "\n";
}

export function downloadFile(filename: string, content: string, type: string): void {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

export function slugify(text: string): string {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "game";
}

/** Split "Ash grey #5B5B5B" into a name and a CSS color, if a hex code is present. */
export function parseSwatch(entry: string): { name: string; color: string | null } {
  const match = entry.match(/#(?:[0-9a-f]{3}|[0-9a-f]{6})\b/i);
  return {
    name: match ? entry.replace(match[0], "").replace(/[\s(),:-]+$/, "").trim() || match[0] : entry,
    color: match ? match[0] : null,
  };
}
