# ADR-0004: Aquisição de arquivos apenas por canais autorizados

**Status:** aceita (31/10/2026)

**Contexto.** O pedido previa baixar vídeos de fontes autorizadas. Porém as [Developer Policies do YouTube](https://developers.google.com/youtube/terms/developer-policies) proíbem baixar ou armazenar conteúdo audiovisual do YouTube sem aprovação prévia por escrito **do YouTube** (III.E.1) e proíbem acessá-lo por outra tecnologia que não a API (III.I.14). A API não oferece download de vídeos. A licença Creative Commons ou o aval do dono do canal resolvem o direito autoral, mas não essa regra da plataforma. Ferramentas como yt-dlp descumpririam a política e colocariam em risco o projeto de API e o canal.

**Decisão.** Separar **descoberta** de **aquisição**.

- A descoberta pode usar a YouTube Data API, somente para metadados.
- A aquisição passa por uma interface `AssetProvider`, com estas implementações:

| Provider | Uso | Automático? |
|----------|-----|-------------|
| `manual_upload` | Upload pelo painel, incluindo originais do próprio canal | Não |
| `partner_drop` | Pasta ou bucket onde um parceiro deposita arquivos | Sim |
| `direct_url` | Link direto fornecido pelo parceiro ou pelo dono | Sim |
| `internet_archive`, `wikimedia_commons` | Acervos que oferecem download e declaram licença por item | Sim |

Não haverá provider que baixe do YouTube. Se o YouTube conceder aprovação por escrito, ela será registrada e o provider poderá ser criado, pois a interface permite isso. Vídeos autorizados sem arquivo ficam em `AWAITING_ASSET`.

**Implementados até agora (Fase 4):** `manual_upload` e `direct_url`. Os demais entram quando houver um parceiro ou acervo real para testá-los. Um link do YouTube informado em `direct_url` é sempre recusado.

**Consequências.** O conteúdo próprio exige enviar os originais, em vez de buscá-los no canal. Vídeos CC encontrados no YouTube entram como referência, mas o arquivo precisa vir de outra origem. **A meta de 10 vídeos por semana passa a depender de acervo próprio e de parceiros que forneçam arquivos**: é a maior limitação operacional do produto e por isso aparece no painel. Em troca, o rastro de origem fica mais forte, pois cada `video_asset` guarda o método, a origem e o hash do arquivo.
