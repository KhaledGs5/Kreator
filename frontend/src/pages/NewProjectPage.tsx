import { ArrowLeft, Sparkles } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../api/client";
import { ProjectForm } from "../components/ProjectForm";
import { useToast } from "../components/Toast";

export function NewProjectPage() {
  const navigate = useNavigate();
  const toast = useToast();
  const [autopilot, setAutopilot] = useState(true);

  return (
    <div className="page page-narrow">
      <Link to="/" className="back-link">
        <ArrowLeft size={16} /> Studio
      </Link>
      <header className="page-header">
        <div>
          <h1>What game do you want to make?</h1>
          <p className="page-subtitle">Describe it the way you'd pitch it to a friend. Kreator's agents take it from there.</p>
        </div>
      </header>
      <label className="autopilot-choice">
        <input type="checkbox" checked={autopilot} onChange={(e) => setAutopilot(e.target.checked)} />
        <Sparkles size={16} />
        <span>
          <strong>Build the whole game automatically</strong>
          <span className="muted"> design, world, code, art, 3D casting, play-test and release, with no clicks in between</span>
        </span>
      </label>
      <div className="card form-card">
        <ProjectForm
          submitLabel="Create game"
          showExamples
          onSubmit={async (values) => {
            const project = await api.createProject(values);
            if (autopilot) {
              try {
                await api.startAutopilot(project.id);
                toast(`"${project.name}" created: the agents are building the whole game`);
              } catch (err) {
                toast(err instanceof Error ? err.message : "Couldn't start the autopilot", "error");
              }
            } else {
              toast(`"${project.name}" created`);
            }
            navigate(`/projects/${project.id}`);
          }}
        />
      </div>
    </div>
  );
}
