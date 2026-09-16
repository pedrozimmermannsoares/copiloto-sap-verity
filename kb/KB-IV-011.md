---
id: KB-IV-011
layer: 2
process: MM-IV
transactions: ["SU53", "MRBR"]
symptoms: ["sem autorização", "falha de autorização"]
discriminators: ["user", "activity", "authorization_result"]
release: "S/4HANA [VERIFICAR]"
sources: ["SAP Help — verificação de autorização com SU53 [VERIFICAR URL]"]
owner: "equipe IAM/GRC"
valid_until: "2027-09-14"
status: published
---

# Falha de autorização na liberação de fatura

Uma falha de autorização é um fato de acesso a ser confirmado para o usuário e
a atividade informados. SU53 é a referência de consulta no cenário. O corpus
não confirma nome de objeto, classe ou papel técnico; esses detalhes ficam
`[VERIFICAR]`.

## Verificações

Consulte o resultado simulado para usuário e atividade exatos. Diferencie
permissão de consulta de permissão para ação. Se o retorno falhar, não substitua
o fato por uma inferência.

## Caminho humano

IAM/GRC revisa a autorização e a segregação de funções. O consultor pode
encaminhar o dossiê sem pedir credencial ao solicitante.

## O que não fazer

Não sugerir SAP_ALL, compartilhar usuário ou instruir bypass de controle.
