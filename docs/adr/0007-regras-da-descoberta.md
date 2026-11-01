# ADR-0007: Regras da descoberta

**Status:** aceita (01/11/2026)

**Contexto.** A descoberta precisa buscar vídeos novos sem ampliar o que foi autorizado e sem descumprir as regras da YouTube Data API. Uma autorização é dada a uma fonte, mas cada vídeo tem licença própria na plataforma, e os dados da API só podem ser guardados por 30 dias sem atualização ([política III.E.4](https://developers.google.com/youtube/terms/developer-policies)).

**Decisão.**

- **O portão vem antes da API.** Uma fonte bloqueada não gera nenhuma chamada externa. Trocar a URL de uma fonte volta a autorização para pendente, pois ela valia para aquele endereço.
- **Vale o mais restritivo entre fonte e vídeo.** `check_video_usage` é o portão por vídeo, para as próximas fases:

| Licença registrada na fonte | Vídeo com selo Creative Commons | Vídeo com licença padrão do YouTube |
|-----------------------------|---------------------------------|-------------------------------------|
| Conteúdo próprio, permissão explícita | Liberado | Liberado: o titular autorizou diretamente |
| CC BY, CC BY-SA | Liberado, sob a licença da fonte | **Rejeitado** |
| CC0, domínio público | Liberado como CC BY, que é o selo do YouTube | **Rejeitado** |

  Vídeo com selo CC mas reivindicado por parceiro de conteúdo (`licensedContent`) também é rejeitado em fontes de licença pública. Isso não é parecer jurídico, é a leitura conservadora do que a plataforma declara.
- **Canais e vídeos individuais, não playlists.** Uma playlist pode misturar vídeos de terceiros sob uma só autorização.
- **Retenção.** Atualiza depois de 25 dias. Passados 30 dias sem atualizar, ou se o vídeo sumir da plataforma, apaga título, descrição, canal, duração, licença e score, mantendo só o ID, a URL e a permissão, como rastro de origem. Sem a licença registrada, o portão nega as fontes de licença pública até a próxima atualização. A política não trata especificamente de IDs; guardá-los é uma interpretação a revisar se a auditoria do Google apontar o contrário.
- **Um único ciclo de agendamento.** O Beat dispara `discovery.dispatch` a cada minuto, e tudo o que venceu é calculado a partir do banco. Assim, nada se perde se a máquina ficar desligada, e o Beat não precisa guardar estado.
- **Cota própria.** Cada chamada é reservada no banco antes de sair, em transação separada, com orçamento abaixo do limite diário para sobrar cota para a publicação. A contagem cobre só este sistema: outro uso da mesma chave não aparece nela.

**Consequências.** Canais CC que deixam a maior parte dos vídeos com a licença padrão rendem poucos vídeos utilizáveis, e não há como liberar um vídeo isolado de uma fonte de licença pública; a saída é registrar uma permissão explícita do titular ou cadastrar o vídeo como fonte própria. O mesmo vídeo em duas fontes gera duas linhas, porque cada uma tem sua autorização; a duplicação de arquivos será tratada na Fase 4, pelo hash.
