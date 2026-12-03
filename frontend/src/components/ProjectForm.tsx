import { LoaderCircle, Sparkles } from "lucide-react";
import { useState, type FormEvent } from "react";
import type { ProjectCreate } from "../api/types";
import { ENGINES, EXAMPLE_IDEAS, GENRES, PLATFORMS } from "../lib/catalog";

const EMPTY: ProjectCreate = {
  name: "",
  description: "",
  genre: "",
  game_engine: "godot",
  platform: "desktop",
};

type Errors = Partial<Record<keyof ProjectCreate, string>>;

function validate(values: ProjectCreate): Errors {
  const errors: Errors = {};
  const name = values.name.trim();
  if (!name) errors.name = "Give your game a name.";
  else if (name.length > 100) errors.name = "Keep the name under 100 characters.";
  if (values.description.trim().length < 10) errors.description = "Describe your game in at least 10 characters.";
  const genre = values.genre.trim();
  if (!genre) errors.genre = "Pick or type a genre.";
  else if (genre.length > 50) errors.genre = "Keep the genre under 50 characters.";
  return errors;
}

interface ProjectFormProps {
  initial?: ProjectCreate;
  submitLabel: string;
  onSubmit: (values: ProjectCreate) => Promise<void>;
  onCancel?: () => void;
  showExamples?: boolean;
}

export function ProjectForm({ initial = EMPTY, submitLabel, onSubmit, onCancel, showExamples }: ProjectFormProps) {
  const [values, setValues] = useState<ProjectCreate>(initial);
  const [errors, setErrors] = useState<Errors>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  function set<K extends keyof ProjectCreate>(key: K, value: ProjectCreate[K]) {
    setValues((v) => ({ ...v, [key]: value }));
    if (errors[key]) setErrors((e) => ({ ...e, [key]: undefined }));
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const found = validate(values);
    setErrors(found);
    if (Object.keys(found).length > 0) return;

    setSubmitting(true);
    setServerError(null);
    try {
      await onSubmit({
        ...values,
        name: values.name.trim(),
        description: values.description.trim(),
        genre: values.genre.trim().toLowerCase(),
      });
    } catch (err) {
      setServerError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form className="project-form" onSubmit={handleSubmit} noValidate>
      <div className="field">
        <label htmlFor="description" className="field-label">
          Describe your game
        </label>
        <textarea
          id="description"
          className={`input textarea-hero ${errors.description ? "invalid" : ""}`}
          rows={5}
          placeholder="A 2D survival game where a player fights zombies, collects resources, builds shelters and survives increasingly difficult nights…"
          value={values.description}
          onChange={(e) => set("description", e.target.value)}
        />
        {errors.description && <span className="field-error">{errors.description}</span>}
        {showExamples && (
          <div className="examples">
            <span className="examples-label">
              <Sparkles size={14} /> Try an idea
            </span>
            {EXAMPLE_IDEAS.map(({ title, ...idea }) => (
              <button
                type="button"
                key={title}
                className="chip"
                onClick={() => {
                  setValues(idea);
                  setErrors({});
                }}
              >
                {title}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="field-row">
        <div className="field">
          <label htmlFor="name" className="field-label">
            Game name
          </label>
          <input
            id="name"
            className={`input ${errors.name ? "invalid" : ""}`}
            placeholder="Last Light"
            maxLength={100}
            value={values.name}
            onChange={(e) => set("name", e.target.value)}
          />
          {errors.name && <span className="field-error">{errors.name}</span>}
        </div>
        <div className="field">
          <label htmlFor="genre" className="field-label">
            Genre
          </label>
          <input
            id="genre"
            className={`input ${errors.genre ? "invalid" : ""}`}
            placeholder="survival"
            list="genres"
            maxLength={50}
            value={values.genre}
            onChange={(e) => set("genre", e.target.value)}
          />
          <datalist id="genres">
            {GENRES.map((g) => (
              <option key={g} value={g} />
            ))}
          </datalist>
          {errors.genre && <span className="field-error">{errors.genre}</span>}
        </div>
      </div>

      <fieldset className="field">
        <legend className="field-label">Game engine</legend>
        <div className="choice-grid">
          {ENGINES.map((engine) => (
            <label key={engine.value} className={`choice ${values.game_engine === engine.value ? "selected" : ""}`}>
              <input
                type="radio"
                name="game_engine"
                value={engine.value}
                checked={values.game_engine === engine.value}
                onChange={() => set("game_engine", engine.value)}
              />
              <span className="choice-title">{engine.label}</span>
              <span className="choice-blurb">{engine.blurb}</span>
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset className="field">
        <legend className="field-label">Platform</legend>
        <div className="segmented">
          {PLATFORMS.map(({ value, label, icon: Icon }) => (
            <label key={value} className={`segment ${values.platform === value ? "selected" : ""}`}>
              <input
                type="radio"
                name="platform"
                value={value}
                checked={values.platform === value}
                onChange={() => set("platform", value)}
              />
              <Icon size={16} />
              {label}
            </label>
          ))}
        </div>
      </fieldset>

      {serverError && <div className="alert alert-danger">{serverError}</div>}

      <div className="form-actions">
        {onCancel && (
          <button type="button" className="button button-ghost" onClick={onCancel}>
            Cancel
          </button>
        )}
        <button type="submit" className="button button-primary" disabled={submitting}>
          {submitting && <LoaderCircle size={16} className="spin" />}
          {submitLabel}
        </button>
      </div>
    </form>
  );
}
