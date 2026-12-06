import type { ReactElement } from 'react';
import { Brain, Database, Mic, Radio, Volume2 } from 'lucide-react';
import type { AlfredStatus, ServiceStatus } from '../../../main/types';

const labels: Record<AlfredStatus, string> = {
  idle: 'Inactivo',
  wake_word_listening: 'Esperando "Alfred"',
  listening: 'Escuchando',
  thinking: 'Pensando',
  executing_action: 'Ejecutando',
  generating_voice: 'Generando voz',
  speaking: 'Hablando',
  voice_paused: 'Voz en pausa',
  suspended: 'Suspendido',
  error: 'Error recuperable', cancelled: 'Cancelado', waiting_confirmation: 'Esperando confirmación'
};

interface StatusPanelProps {
  status: AlfredStatus;
  services: ServiceStatus;
  micAvailable: boolean | null;
  wakeSupported: boolean;
  wakeEnabled: boolean;
}

export function StatusPanel({ status, services, micAvailable, wakeSupported, wakeEnabled }: StatusPanelProps): ReactElement {
  return (
    <div className="status-panel">
      <div className={`status-orb ${status}`}>
        <span />
        <strong>{labels[status]}</strong>
      </div>
      <div className="service-grid">
        <ServiceItem active={services.hasLocalChat === true} icon={<Brain size={16} />} label={services.hasLocalChat ? "Chat local disponible" : "Chat local no disponible"} />
        <ServiceItem active={services.hasVoiceProvider === true} icon={<Volume2 size={16} />} label={services.hasVoiceProvider ? 'Voz local disponible' : 'Voz local no disponible'} />
        <ServiceItem active={services.hasMemory} icon={<Database size={16} />} label="Memoria" />
        <ServiceItem active={micAvailable === true} icon={<Mic size={16} />} label="Microfono" />
        <ServiceItem active={wakeSupported && wakeEnabled} icon={<Radio size={16} />} label="Alfred" />
      </div>
    </div>
  );
}

function ServiceItem({ active, icon, label }: { active: boolean; icon: ReactElement; label: string }): ReactElement {
  return (
    <span className={active ? 'service active' : 'service'}>
      {icon}
      {label}
    </span>
  );
}
