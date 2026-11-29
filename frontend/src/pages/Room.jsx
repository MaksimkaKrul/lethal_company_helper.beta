import { useState, useRef, useEffect } from "react";
import { useParams, useLocation, useNavigate } from "react-router-dom";
import QuotaTable from "../components/QuotaTable";
import Museum from "../components/Museum";
import PlayersList from "../components/PlayersList";
import { useRoomStore } from "../store/roomStore";
import { WebSocketStatus } from "../websocket/ws";
import { apiClient } from "../api/client";
import { QUOTA_STRATEGIES, DEFAULT_STRATEGY } from "../utils/quotaStrategies";

const createEmptyQuota = (id, quotaValue = "") => ({
    id: id,
    quota: quotaValue,
    sold: 0,
    day1: { moon: 'Experimentation', weather: 'Clear', collected: 0 },
    day2: { moon: 'Experimentation', weather: 'Clear', collected: 0 },
    day3: { moon: 'Experimentation', weather: 'Clear', collected: 0 },
});

export default function Room({ user }) {
    const { roomId } = useParams();
    const location = useLocation();
    const navigate = useNavigate();
    const fileInputRef = useRef(null);
    const copyTimeoutRef = useRef(null);

    const [activeTab, setActiveTab] = useState("Quota");
    const [scale, setScale] = useState(1.0);
    const [roomInfo, setRoomInfo] = useState(location.state || null);
    const [copiedToken, setCopiedToken] = useState(false);

    const { status, players, quotas, museum, connect, disconnect, updateQuotas, updateMuseum, setEmoji } = useRoomStore();

    const effectiveQuotas = quotas.length ? quotas : [createEmptyQuota(1, 130)];

    useEffect(() => {
        connect(roomId);
        return () => disconnect();
    }, [roomId, connect, disconnect]);

    useEffect(() => {
        if (roomInfo?.modToken) return;
        let cancelled = false;

        apiClient.get(`/api/rooms/${roomId}/`)
            .then(data => {
                if (!cancelled) setRoomInfo(data);
            })
            .catch(err => console.error(err));

        return () => {
            cancelled = true;
        };
    }, [roomId]);

    useEffect(() => {
        return () => clearTimeout(copyTimeoutRef.current);
    }, []);

    const handleCopyModToken = async () => {
        if (!roomInfo?.modToken) return;
        try {
            await navigator.clipboard.writeText(roomInfo.modToken);
            setCopiedToken(true);
            clearTimeout(copyTimeoutRef.current);
            copyTimeoutRef.current = setTimeout(() => setCopiedToken(false), 2000);
        } catch {
            window.prompt("Copy your Room Mod Token:", roomInfo.modToken);
        }
    };

    const handleExport = () => {
        if (!roomInfo) return;
        const dataToSave = { date: new Date().toISOString(), roomCode: roomInfo.code, quotas: effectiveQuotas, museum };
        const blob = new Blob([JSON.stringify(dataToSave, null, 2)], { type: "application/json" });
        const link = document.createElement("a");
        link.href = URL.createObjectURL(blob);
        link.download = `LethalSave_${roomInfo.code}.json`;
        link.click();
    };

    const handleFileChange = (event) => {
        const file = event.target.files[0];
        if (!file) return;
        const reader = new FileReader();
        reader.onload = (e) => {
            try {
                const imported = JSON.parse(e.target.result);
                if (imported.quotas) updateQuotas(imported.quotas);
                if (imported.museum) updateMuseum(imported.museum);
            } catch (err) { alert("ERROR: Save file corrupted."); }
        };
        reader.readAsText(file);
    };

    const handleResetQuotas = () => {
        if (window.confirm("Reset quota table for everyone?")) {
            updateQuotas([createEmptyQuota(1, 130)]);
        }
    };

    if (!roomInfo) {
        return (
            <div className="screen" style={{display:'block', padding: '20px', color: '#f7a85d'}}>
                <h1 className="logo small">Connecting to Ship Terminal...</h1>
            </div>
        );
    }

    return (
        <div className="screen" style={{display:'block'}}>
            <input type="file" ref={fileInputRef} style={{display: 'none'}} accept=".json" onChange={handleFileChange} />

            {status !== WebSocketStatus.OPEN && (
                <div style={{
                    background: status === WebSocketStatus.FAILED ? '#741b47' : (status === WebSocketStatus.CONNECTING ? '#f6b26b' : '#e06666'),
                    color: '#fff', padding: '5px', textAlign: 'center', fontSize: '12px', fontWeight: 'bold'
                }}>
                    {status === WebSocketStatus.FAILED ? 'CRITICAL: TERMINAL OFFLINE' : 'RE-ESTABLISHING LINK...'}
                </div>
            )}

            <div style={{display:'flex', justifyContent:'space-between', alignItems:'center', padding:'8px 15px', background: '#000', borderBottom: '1px solid #333'}}>
                <div style={{display:'flex', alignItems:'center', gap: 10, flexWrap: 'wrap'}}>
                    <h1 className="logo small" style={{margin:0, fontSize: '18px'}}>
                        Room {roomInfo.code} <span style={{fontSize: 10, color: '#666'}}>v{roomInfo.gameVersion}</span>
                    </h1>
                    <button className="btn" style={{background: '#4b6e32', color: '#fff'}} onClick={handleExport}>SAVE</button>
                    <button className="btn" style={{background: '#e69138'}} onClick={() => fileInputRef.current.click()}>LOAD</button>
                    {roomInfo.modToken && (
                        <button
                            className="btn"
                            style={{background: copiedToken ? '#6aa84f' : '#3d85c6', color: '#fff'}}
                            onClick={handleCopyModToken}
                            title="Copy token to paste into the Lethal Company mod (F9)"
                        >
                            {copiedToken ? "TOKEN COPIED!" : "MOD TOKEN"}
                        </button>
                    )}
                </div>
                <div style={{display:'flex', gap: 15, alignItems:'center'}}>
                    <input type="range" min="0.6" max="1.4" step="0.1" value={scale} onChange={(e) => setScale(Number(e.target.value))} />
                    <button className="btn" onClick={() => navigate("/")}>EXIT</button>
                </div>
            </div>

            <div style={{
                transform: `scale(${scale})`, transformOrigin: 'top center', padding: '10px',
                opacity: status === WebSocketStatus.OPEN ? 1 : 0.6,
                filter: status === WebSocketStatus.OPEN ? 'none' : 'grayscale(50%)'
            }}>
                <div className="tabs">
                    {['Quota', 'Museum', 'Players'].map(t => (
                        <button key={t} className={`tab ${activeTab === t ? 'active' : ''}`} onClick={() => setActiveTab(t)}>{t} Table</button>
                    ))}
                </div>
                <div className="tab-pane active" style={{background: '#111', border: '1px solid #333', borderTop: 'none'}}>
                    {activeTab === 'Quota' && (
                        <QuotaTable
                            quotas={effectiveQuotas}
                            strategy={QUOTA_STRATEGIES[DEFAULT_STRATEGY]}
                            onUpdate={updateQuotas}
                            onAdd={() => updateQuotas([...effectiveQuotas, createEmptyQuota(effectiveQuotas.length + 1)])}
                            onDelete={() => {
                                if (effectiveQuotas.length > 1) {
                                    updateQuotas(effectiveQuotas.slice(0, -1));
                                }
                            }}
                            onReset={handleResetQuotas}
                        />
                    )}
                    {activeTab === 'Museum' && <Museum collectedItems={museum} onUpdate={updateMuseum} />}
                    {activeTab === 'Players' && <PlayersList players={players} currentUser={user} onSetEmoji={setEmoji} />}
                </div>
            </div>
        </div>
    );
}