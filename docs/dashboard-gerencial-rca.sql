-- Cards da aba "Numeros RCA" do painel gerencial que rodam no banco "Data Sheets" do Metabase
-- (BigQuery, tabelas `waid.*`), nao no Postgres do app. Por isso ficam fora de
-- docs/dashboard-gerencial.sql: o teste do C29 roda aquele arquivo no Postgres de teste.
-- O script scripts/conferir_cards_metabase.py confere os dois arquivos contra o Metabase.
--
-- A equipe (grupos internos, dominios da empresa, contas de teste e e-mails pessoais) sai pelo
-- card-base 15841, "Base RCA: membros reais (sem equipe)". Ele e o UNICO lugar com os e-mails
-- pessoais e por isso NAO esta neste arquivo (C26 do plano-correcoes-2, 2026-12-21).

-- name: rca_usuarios_cadastrados
-- card: 14822
-- Usuarios reais cadastrados no Medico 360: vinculo ativo com acesso em grupo [CFM],
-- [Cursos Active] ou [ONBOARDING]. Os [ONBOARDING] entram tambem com tenant nulo, porque parte
-- deles esta sem tenant na Waid.
WITH grupos_m360 AS (
    SELECT group_id
    FROM waid.groups
    WHERE (tenant_id = 1 AND (STARTS_WITH(name, '[CFM]') OR STARTS_WITH(name, '[Cursos Active]')))
       OR (STARTS_WITH(name, '[ONBOARDING]') AND (tenant_id = 1 OR tenant_id IS NULL))
),
universo AS (
    SELECT DISTINCT gm.member_id
    FROM waid.group_members gm
    JOIN grupos_m360 USING (group_id)
    WHERE gm.is_stale IS NOT TRUE
      AND gm.has_access
)
SELECT COUNT(*) AS usuarios_cadastrados
FROM {{#15841-base-rca-membros-reais-sem-equipe}} r
WHERE r.member_id IN (SELECT member_id FROM universo);

-- name: rca_lista_usuarios
-- card: 14917
-- Lista nominal dos usuarios cadastrados, com profissao e especialidade (vem dos grupos da Waid;
-- o campo de profissao do cadastro esta vazio). Mesmo universo do card 14822.
WITH grupos_m360 AS (
    SELECT group_id, name
    FROM waid.groups
    WHERE (tenant_id = 1 AND (STARTS_WITH(name, '[CFM]') OR STARTS_WITH(name, '[Cursos Active]')))
       OR (STARTS_WITH(name, '[ONBOARDING]') AND (tenant_id = 1 OR tenant_id IS NULL))
),
vinculos AS (
    SELECT gm.member_id, g.name AS grupo
    FROM waid.group_members gm
    JOIN grupos_m360 g USING (group_id)
    WHERE gm.is_stale IS NOT TRUE
      AND gm.has_access
),
membros_reais AS (
    SELECT member_id, name, email
    FROM {{#15841-base-rca-membros-reais-sem-equipe}}
    WHERE member_id IN (SELECT member_id FROM vinculos)
),
grupos_por_pessoa AS (
    SELECT v.member_id,
           LOGICAL_OR(STARTS_WITH(v.grupo, '[CFM]') OR REGEXP_CONTAINS(v.grupo, r'Médico\(a\)')) AS eh_medico,
           LOGICAL_OR(REGEXP_CONTAINS(v.grupo, r'Enfermeiro\(a\)')) AS eh_enfermagem,
           STRING_AGG(DISTINCT IF(STARTS_WITH(v.grupo, '[CFM]') AND v.grupo <> '[CFM] GENERALISTA',
                                  INITCAP(TRIM(SUBSTR(v.grupo, 7))), NULL), ', ') AS especialidades,
           LOGICAL_OR(v.grupo = '[CFM] GENERALISTA') AS eh_generalista
    FROM vinculos v
    GROUP BY v.member_id
)
SELECT r.name AS `Nome`,
       r.email AS `E-mail`,
       CASE
           WHEN g.eh_medico THEN 'Médico'
           WHEN g.eh_enfermagem THEN 'Enfermagem'
           ELSE 'Estudante de Medicina'
       END AS `Profissão`,
       CASE
           WHEN NOT g.eh_medico THEN NULL
           WHEN g.especialidades IS NOT NULL THEN g.especialidades
           WHEN g.eh_generalista THEN 'Generalista'
           ELSE 'Não informada'
       END AS `Especialidade`
FROM membros_reais r
JOIN grupos_por_pessoa g USING (member_id)
ORDER BY `Profissão`, `Especialidade`, `Nome`;

-- name: rca_clientes_por_cliente
-- card: 14884
-- Clientes B2B e quantos usuarios reais cada um tem. Cliente = tenant proprio na Waid ou grupos
-- com o nome do cliente. Pfizer soma os tenants Pfizer, ST-ATTRs, Pfizer - Forca de Vendas e
-- ST-ATTRs Espanhol (24, desde 2026-12-21: +6 usuarios). O 18, Pfizer - IOA, foi apagado da
-- Waid. ShUa e da AstraZeneca. Mesma lista de andares de app/medicina/canal.py.
WITH clientes AS (
    SELECT cliente FROM UNNEST(['Pfizer', 'AstraZeneca', 'SBC', 'Lilly', 'Novartis', 'Boston']) AS cliente
),
grupos_cliente AS (
    SELECT group_id,
        CASE
            WHEN tenant_id IN (8, 10, 17, 18, 24) OR REGEXP_CONTAINS(name, r'(?i)pfizer|pzfizer') THEN 'Pfizer'
            WHEN tenant_id = 16 OR REGEXP_CONTAINS(name, r'^\[AZ\]|(?i)shua') THEN 'AstraZeneca'
            WHEN tenant_id = 19 OR REGEXP_CONTAINS(name, r'(?i)lilly') THEN 'Lilly'
            WHEN tenant_id = 20 THEN 'Novartis'
            WHEN tenant_id = 22 THEN 'SBC'
            WHEN REGEXP_CONTAINS(name, r'(?i)boston') THEN 'Boston'
        END AS cliente
    FROM waid.groups
    WHERE is_stale IS NOT TRUE
),
membros_reais AS (
    SELECT member_id, member_uuid
    FROM {{#15841-base-rca-membros-reais-sem-equipe}}
),
logins_ok AS (
    SELECT DISTINCT member_uuid
    FROM waid.access_logs
    WHERE is_ok
),
usuarios_cliente AS (
    SELECT DISTINCT g.cliente, r.member_id,
           (r.member_uuid IN (SELECT member_uuid FROM logins_ok)) AS tem_login
    FROM waid.group_members gm
    JOIN grupos_cliente g USING (group_id)
    JOIN membros_reais r USING (member_id)
    WHERE g.cliente IS NOT NULL
      AND gm.is_stale IS NOT TRUE
      AND gm.has_access
)
SELECT c.cliente AS `Cliente`,
       COUNT(DISTINCT u.member_id) AS `Usuários`,
       COUNT(DISTINCT IF(u.tem_login, u.member_id, NULL)) AS `Usuários com login`
FROM clientes c
LEFT JOIN usuarios_cliente u USING (cliente)
GROUP BY c.cliente
ORDER BY `Usuários` DESC, `Cliente`;

-- name: rca_clientes_total
-- card: 14885
-- Clientes B2B: total de clientes e quantos ja tem usuarios reais (le o card 14884).
WITH clientes AS ( SELECT * FROM {{#14884-clientes-b2b-usuarios-por-cliente}} )
SELECT COUNT(*) AS clientes_b2b, COUNTIF(`Usuários` > 0) AS clientes_com_usuarios FROM clientes;

-- name: rca_cursos
-- card: 14820
-- Cursos do Medico 360 na Waid desde o lancamento: abertos (matriculas) e concluidos, so de
-- usuarios reais. E a base dos cards 14851 e 14821 e fica no fim da aba.
WITH grupos_m360 AS (
    SELECT group_id
    FROM waid.groups
    WHERE (tenant_id = 1 AND (STARTS_WITH(name, '[CFM]') OR STARTS_WITH(name, '[Cursos Active]')))
       OR (STARTS_WITH(name, '[ONBOARDING]') AND (tenant_id = 1 OR tenant_id IS NULL))
),
grupos_conteudo AS (
    SELECT group_id
    FROM waid.groups
    WHERE tenant_id = 1
       OR (STARTS_WITH(name, '[ONBOARDING]') AND tenant_id IS NULL)
),
universo AS (
    SELECT DISTINCT gm.member_id
    FROM waid.group_members gm
    JOIN grupos_m360 USING (group_id)
    WHERE gm.is_stale IS NOT TRUE
      AND gm.has_access
),
membros_reais AS (
    SELECT member_id
    FROM {{#15841-base-rca-membros-reais-sem-equipe}}
    WHERE member_id IN (SELECT member_id FROM universo)
),
cursos_m360 AS (
    SELECT DISTINCT cg.content_id
    FROM waid.content_groups cg
    JOIN grupos_conteudo USING (group_id)
    WHERE cg.is_stale IS NOT TRUE
),
matriculas AS (
    SELECT DISTINCT e.enrollment_id, e.content_id, e.member_id, e.finished_at
    FROM waid.enrollments e
    JOIN cursos_m360 USING (content_id)
    JOIN membros_reais USING (member_id)
    WHERE e.is_stale IS NOT TRUE
)
SELECT c.title AS `Curso`,
       COUNT(*) AS `Abertos`,
       COUNTIF(m.finished_at IS NOT NULL) AS `Concluídos`
FROM matriculas m
JOIN waid.contents c USING (content_id)
GROUP BY c.title
ORDER BY `Concluídos` DESC, `Abertos` DESC;

-- name: rca_cursos_abertos
-- card: 14851
-- Total de cursos abertos (matriculas) por usuarios reais do Medico 360, desde o lancamento
-- (le o card 14820).
WITH cursos AS ( SELECT * FROM {{#14820-cursos-do-medico-360-abertos-e-concluidos}} )
SELECT SUM(`Abertos`) AS cursos_abertos FROM cursos;

-- name: rca_cursos_concluidos
-- card: 14821
-- Total de cursos concluidos por usuarios reais do Medico 360 (le o card 14820).
WITH cursos AS ( SELECT * FROM {{#14820-cursos-do-medico-360-matriculas-e-conclusoes}} )
SELECT SUM(`Concluídos`) AS cursos_concluidos FROM cursos;
