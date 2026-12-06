import { useEffect, useState } from 'react';
import type { ManagedProfile } from '../../../main/music/profiles';
import type { FileLocation } from '../../../main/authorizedFiles';
import type { WindowsApp } from '../../../main/windowsTools';
export function SettingsPanel({ onNotice, onSaved }: {
    onNotice: (s: string) => void;
    onSaved: () => Promise<void>;
}) {
    const [settings, setSettings] = useState<Awaited<ReturnType<typeof window.alfred.getSettings>> | null>(null);
    const [profiles, setProfiles] = useState<ManagedProfile[]>([]), [profileName, setProfileName] = useState('');
    const [folders, setFolders] = useState<FileLocation[]>([]), [apps, setApps] = useState<WindowsApp[]>([]), [allowed, setAllowed] = useState<string[]>([]);
    const [clientId, setClientId] = useState(''), [redirectUri, setRedirectUri] = useState('http://127.0.0.1:43821/callback');
    const [devices, setDevices] = useState<Array<{
        id: string;
        name: string;
        is_active: boolean;
    }>>([]);
    const [openaiKey, setOpenaiKey] = useState(''), [elevenKey, setElevenKey] = useState('');
    const [voiceId, setVoiceId] = useState(''), [model, setModel] = useState(''), [stt, setStt] = useState(''), [tts, setTts] = useState('');
    const [alias, setAlias] = useState(''), [playlist, setPlaylist] = useState(''), [aliasPlatform, setAliasPlatform] = useState<'youtube' | 'spotify'>('spotify'), [account, setAccount] = useState('');
    const active = profiles.find(p => p.active);
    async function attempt(fn: () => Promise<unknown>) { try {
        await fn();
    }
    catch (e) {
        onNotice(e instanceof Error ? e.message : 'No se pudo completar la configuración.');
    } }
    useEffect(() => { void attempt(async () => { const s = await window.alfred.getSettings(); setSettings(s); setVoiceId(s.elevenlabsVoiceId); setModel(s.openaiModel); setStt(s.transcriptionModel); setTts(s.elevenlabsModel); setProfiles(await window.alfred.profiles()); setFolders(await window.alfred.locations()); const spotify = await window.alfred.spotifyConfiguration(); setClientId(spotify.clientId); setRedirectUri(spotify.redirectUri); setAllowed(await window.alfred.allowedApps()); }); }, []);
    return <section className="settings-panel">
  <h2>Configuración</h2>
  <details><summary>Servicios y privacidad</summary>
   <p>OpenAI recibe mensajes, contexto seleccionado y audio para transcripción. ElevenLabs recibe el texto que ALFRED leerá. Los archivos y las capturas adicionales requieren autorización. Las claves se cifran con Windows y no se muestran de nuevo.</p>
   <form onSubmit={e => { e.preventDefault(); void attempt(async () => { const s = await window.alfred.saveSettings({ OPENAI_API_KEY: openaiKey, ELEVENLABS_API_KEY: elevenKey, ELEVENLABS_VOICE_ID: voiceId, OPENAI_MODEL: model, OPENAI_TRANSCRIBE_MODEL: stt, ELEVENLABS_MODEL_ID: tts }); setSettings(s); setOpenaiKey(''); setElevenKey(''); await onSaved(); onNotice('Configuración guardada.'); }); }}>
    <label>Clave OpenAI {settings?.hasOpenAI ? '(guardada)' : ''}<input type="password" autoComplete="off" value={openaiKey} onChange={e => setOpenaiKey(e.target.value)}/></label>
    <label>Modelo de conversación<input value={model} onChange={e => setModel(e.target.value)}/></label>
    <label>Modelo de transcripción<input value={stt} onChange={e => setStt(e.target.value)}/></label>
    <label>Clave ElevenLabs {settings?.hasElevenLabs ? '(guardada)' : ''}<input type="password" autoComplete="off" value={elevenKey} onChange={e => setElevenKey(e.target.value)}/></label>
    <label>ID de voz<input value={voiceId} onChange={e => setVoiceId(e.target.value)}/></label>
    <label>Modelo de voz<input value={tts} onChange={e => setTts(e.target.value)}/></label>
    <button>Guardar servicios</button>
   </form>
   <button onClick={() => void attempt(async () => onNotice((await window.alfred.diagnoseVoice()).message))}>Diagnosticar acceso a ElevenLabs</button>
   <label><input type="checkbox" checked={settings?.autoStart ?? false} disabled={!settings?.installed} onChange={e => void attempt(async () => setSettings(await window.alfred.saveSettings({ autoStart: e.target.checked })))}/>Iniciar ALFRED con Windows</label>
   {!settings?.installed && <p>El inicio automático se configura desde la aplicación instalada.</p>}
   <p>La X cierra ALFRED completamente. No se queda escuchando ni ofrece recordatorios estando cerrado.</p>
  </details>
  <details><summary>Cuentas, perfiles y Spotify</summary>
   <label>Perfil activo<select value={active?.id || ''} onChange={e => void attempt(async () => { await window.alfred.selectProfile(e.target.value); setProfiles(await window.alfred.profiles()); setDevices([]); })}>{profiles.map(p => <option key={p.id} value={p.id}>{p.name}{p.spotify ? ' — ' + p.spotify.displayName : ''}</option>)}</select></label>
   <form onSubmit={e => { e.preventDefault(); void attempt(async () => { await window.alfred.createProfile(profileName); setProfiles(await window.alfred.profiles()); setProfileName(''); }); }}><label>Nuevo perfil<input value={profileName} onChange={e => setProfileName(e.target.value)}/></label><button disabled={!profileName.trim()}>Crear perfil separado</button></form>
   <form onSubmit={e => { e.preventDefault(); void attempt(async () => { await window.alfred.configureSpotify({ clientId, redirectUri }); onNotice('Spotify configurado. Registre la URI de retorno en su aplicación de Spotify antes de conectar.'); }); }}><label>Spotify Client ID<input value={clientId} onChange={e => setClientId(e.target.value)}/></label><label>URI de retorno<input value={redirectUri} onChange={e => setRedirectUri(e.target.value)}/></label><button>Guardar Spotify</button></form>
   <p>Requiere una aplicación de Spotify autorizada, permisos de usuario y un dispositivo compatible. Premium por sí solo no concede acceso a la API.</p>
   <button disabled={!active || !clientId} onClick={() => void attempt(async () => { const r = await window.alfred.authorizeSpotify(active!.id); onNotice(r.summary); setProfiles(await window.alfred.profiles()); })}>Conectar Spotify en este perfil</button>
   <button disabled={!active} onClick={() => void attempt(async () => setDevices(await window.alfred.spotifyDevices(active!.id)))}>Buscar dispositivos Spotify</button>
   {devices.map(d => <button key={d.id} onClick={() => void attempt(async () => { await window.alfred.selectSpotifyDevice(active!.id, d.id); onNotice('Dispositivo Spotify seleccionado.'); })}>{d.name}{d.is_active ? ' (activo)' : ''}</button>)}
   <form onSubmit={e => { e.preventDefault(); void attempt(async () => { await window.alfred.setPlaylistAlias({ profileId: active!.id, platform: aliasPlatform, accountId: aliasPlatform === 'spotify' ? (active?.spotify?.accountId || account) : account, alias, playlistId: playlist }); onNotice('Alias de playlist guardado para esta cuenta y perfil.'); }); }}>
    <h3>Alias de playlist</h3><label>Plataforma<select value={aliasPlatform} onChange={e => setAliasPlatform(e.target.value as 'youtube' | 'spotify')}><option value="spotify">Spotify</option><option value="youtube">YouTube</option></select></label>
    <label>Alias<input placeholder="mi lista del gimnasio" value={alias} onChange={e => setAlias(e.target.value)}/></label>
    <label>Enlace o ID real de playlist<input value={playlist} onChange={e => setPlaylist(e.target.value)}/></label>
    {aliasPlatform === 'youtube' && <label>Cuenta de YouTube en este perfil<input value={account} onChange={e => setAccount(e.target.value)}/></label>}
    <button disabled={!active || !alias || !playlist}>Guardar alias</button>
   </form>
  </details>
  <details><summary>Archivos y aplicaciones autorizados</summary>
   <p>ALFRED puede leer, buscar y crear archivos nuevos en las ubicaciones elegidas. Conserva los archivos existentes.</p>
   <button onClick={() => void attempt(async () => setFolders(await window.alfred.authorizeFolder()))}>Autorizar una carpeta</button>
   <ul>{folders.map(f => <li key={f.id}>{f.name}<small>{f.path}</small></li>)}</ul>
   <button onClick={() => void attempt(async () => setApps(await window.alfred.installedApps()))}>Detectar aplicaciones instaladas</button>
   <div className="app-picker">{apps.map(a => <label key={a.id}><input type="checkbox" checked={allowed.includes(a.id)} onChange={e => { const next = e.target.checked ? [...allowed, a.id] : allowed.filter(x => x !== a.id); void attempt(async () => setAllowed(await window.alfred.configureApps(next))); }}/>{a.name}</label>)}</div>
  </details>
 </section>;
}
