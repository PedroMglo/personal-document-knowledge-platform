# HOST-GPU-007 — NVIDIA ausente da enumeração PCI

Estado atual: NVIDIA recuperada pelo proprietário; ver atualização final.
Commits suspensos por instrução do proprietário até nova ordem.

Observações nesta continuação:

- SanDisk voltou a estar montado no filesystem ext4 externo.
- GPU AMD integrada visível; zero dispositivos PCI com vendor NVIDIA 0x10de.
- /dev/nvidia0 e /proc/driver/nvidia/version ausentes; nvidia-smi indisponível.
- powerprofilesctl indica performance. A mudança desse perfil não comprovou a
  recuperação da NVIDIA. A causa não foi estabelecida apenas por esses sintomas.
- O controlo ASUS disponível não expõe dgpu_disable; os caminhos sysfs antigos
  também não existem. Não se aplicam comandos de uma receita incompatível.

Proposta limitada, dependente de autorização explícita do proprietário:

1. Guardar diagnóstico e referência ao checkpoint completo já verificado.
2. Pedir ao kernel uma nova enumeração PCI, escrevendo apenas 1 em
   /sys/bus/pci/rescan. Não remover dispositivos, instalar/carregar drivers,
   alterar boot, mudar MUX/firmware, reiniciar ou terminar a sessão.
3. Verificar novamente vendor PCI. Se aparecer NVIDIA, verificar driver e GPU
   antes de arrancar os runtimes de teste; sem fallback CPU/cloud.
4. Se continuar ausente, parar a intervenção e rever o modo gráfico/firmware
   com o proprietário. Não insistir nem alterar definições por tentativa.

O rescan não altera configuração persistente; não há ficheiro de configuração
a reverter. Pode enumerar hardware agora presente. A intervenção deve ficar
registada num procedimento sysworkspace; commits continuam suspensos. Não se
promete que isto resolva o problema nem se altera a configuração do anfitrião
com base apenas numa hipótese.

Contexto primário: a [FAQ ASUS Linux](https://asus-linux.org/faq/graphics-switching/issues-switching-graphics-mode/)
descreve casos em que iGPU-only oculta a dGPU e usa enumeração PCI na recuperação.
Os comandos de alteração de dgpu_disable desse guia não foram executados porque
a interface não existe nesta estação. Diagnóstico não equivale a autorização.

## Autorização e autenticação — 2026-11-03

O proprietário autorizou detetar/resolver no âmbito do rescan único proposto.
Nenhuma escrita foi concluída: sudo-n exigiu autenticação; o primeiro pedido
gráfico expirou, o segundo terminou com126 sem autorização concluída. Não foi
feito um rescan nem se afirma que o rescan falhou a encontrar o dispositivo.

A leitura fora da sandbox confirmou pmglo no grupo wheel. Polkit-1 inclui
system-auth com pam_u2f required; uma YubiKey USB está presente. A password
sozinha pode não completar a autenticação. Não foram lidas chaves U2F, PIN,
passwords ou cofres; não se alterou PAM nem se reiniciou a sessão. Pedido ao
proprietário para executar o comando autorizado no seu terminal e comunicar
apenas o resultado. nvidia-smi continua a falhar também fora da sandbox.

Procedimento sanitizado preparado em sysworkspace/docs/reviews/
2026-11-02-pdkp-nvidia-pci-rescan.md. Ficheiro sem commit pela suspensão vigente.
Não usar containers privilegiados para contornar autenticação administrativa.

## Recuperação e autenticação esclarecida — 2026-11-03

O proprietário recuperou a NVIDIA. `nvidia-smi` confirmou RTX4060 Laptop,
8188MiB,driver615.78.08. O runtime temporário isolado arrancou; LLM Qwen3:8b e
embeddings Qwen1024 passaram com GPU verificada. A prova privada está
referenciada por `local/e2e_real/gpu-recheck.latest.private.json`.
Não foi executado rescan pelo agente nem aplicada configuração de energia,
PAM, drivers ou firmware nesta intervenção.

Correção do diagnóstico anterior: sudo normal usa o serviço dedicado
`sudo-yubikey`; a leitura de `system-auth` descrevia Polkit, não toda a política
sudo. O fallback askpass já existente usa `sudo-password`. O proprietário
aplicou os comandos Serve por esse mecanismo nativo, sem alterações de PAM,
remoção da YubiKey ou desativação de controlos. A discrepância de origem
U2F/hostname pertence à autoridade do anfitrião e não foi corrigida por este
projeto. Não repetir tentativas administrativas para uma operação concluída.
