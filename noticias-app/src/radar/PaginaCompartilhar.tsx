/**
 * A folha de compartilhar FORA do app, no navegador do celular.
 *
 * No app da Waid o Radar roda numa WebView, que não tem a folha de compartilhar
 * (no Android, `navigator.share` nem existe ali). O botão de lá abre esta página
 * no navegador interno do app (Safari View Controller / Chrome Custom Tabs), onde
 * a folha existe e a imagem chega ao WhatsApp, ao Instagram e ao LinkedIn.
 *
 * Aqui não há sessão: o token assinado do caminho dá acesso só ao card daquela
 * notícia. O que a pessoa escolheu no app (destino, cor, assinatura, legenda) vem
 * depois do `#`, que não vai ao servidor.
 */
import { useEffect, useState } from 'react';

import { TelaDeEspera } from '@shared/embed/TelaDeEspera';
import { buscarCompartilhamento } from '../api/news';
import Compartilhar, { DESTINOS_VALIDOS, TEMAS_VALIDOS, type Destino, type Tema } from './Compartilhar';
import { notaDoArtigo, type Nota } from './dados';
import './radar.css';

export default function PaginaCompartilhar() {
  const [token] = useState(() => decodeURIComponent(window.location.pathname.split('/')[2] ?? ''));
  const [escolhas] = useState(() => new URLSearchParams(window.location.hash.slice(1)));
  const [estado, setEstado] = useState<{ nota: Nota } | { erro: string } | null>(null);
  const [aviso, setAviso] = useState<string | null>(null);

  useEffect(() => {
    let vivo = true;
    buscarCompartilhamento(token)
      .then((a) => { if (vivo) setEstado({ nota: notaDoArtigo(a) }); })
      .catch((e: unknown) => {
        if (vivo) setEstado({ erro: e instanceof Error ? e.message : 'Não deu para abrir este card.' });
      });
    return () => { vivo = false; };
  }, [token]);

  useEffect(() => {
    if (!aviso) return;
    const t = setTimeout(() => setAviso(null), 2600);
    return () => clearTimeout(t);
  }, [aviso]);

  if (!estado) return <TelaDeEspera mensagem="Preparando o card…" />;
  if ('erro' in estado) {
    return <div className="rd-app"><div className="rd-msg"><b>Não deu para abrir este card</b><br />{estado.erro}</div></div>;
  }

  const d = escolhas.get('d') ?? '';
  const t = escolhas.get('t') ?? '';
  const nome = (escolhas.get('n') ?? '').slice(0, 80);
  const crm = (escolhas.get('c') ?? '').slice(0, 30);
  return (
    <div className="rd-app">
      <Compartilhar
        nota={estado.nota}
        temaInicial={(TEMAS_VALIDOS.has(t) ? t : 'noite') as Tema}
        aoAvisar={setAviso}
        inicial={{
          destino: (DESTINOS_VALIDOS.has(d) ? d : 'whats') as Destino,
          assinatura: nome ? { nome, crm } : null,
          legenda: escolhas.get('l'),
          assinar: escolhas.get('a') !== '0',
        }}
      />
      {aviso && <div className="rd-toast" role="status">{aviso}</div>}
    </div>
  );
}
