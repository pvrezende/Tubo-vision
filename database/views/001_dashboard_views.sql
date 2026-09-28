-- MySQL dump 10.13  Distrib 8.0.45, for Linux (x86_64)
--
-- Host: localhost    Database: capilar_inspecao
-- ------------------------------------------------------
-- Server version	8.0.45

/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET @OLD_CHARACTER_SET_RESULTS=@@CHARACTER_SET_RESULTS */;
/*!40101 SET @OLD_COLLATION_CONNECTION=@@COLLATION_CONNECTION */;
/*!50503 SET NAMES utf8mb4 */;
/*!40103 SET @OLD_TIME_ZONE=@@TIME_ZONE */;
/*!40103 SET TIME_ZONE='+00:00' */;
/*!40014 SET @OLD_UNIQUE_CHECKS=@@UNIQUE_CHECKS, UNIQUE_CHECKS=0 */;
/*!40014 SET @OLD_FOREIGN_KEY_CHECKS=@@FOREIGN_KEY_CHECKS, FOREIGN_KEY_CHECKS=0 */;
/*!40101 SET @OLD_SQL_MODE=@@SQL_MODE, SQL_MODE='NO_AUTO_VALUE_ON_ZERO' */;
/*!40111 SET @OLD_SQL_NOTES=@@SQL_NOTES, SQL_NOTES=0 */;

--
-- Temporary view structure for view `vw_dashboard_resumo_inspecoes`
--

DROP TABLE IF EXISTS `vw_dashboard_resumo_inspecoes`;
/*!50001 DROP VIEW IF EXISTS `vw_dashboard_resumo_inspecoes`*/;
SET @saved_cs_client     = @@character_set_client;
/*!50503 SET character_set_client = utf8mb4 */;
/*!50001 CREATE VIEW `vw_dashboard_resumo_inspecoes` AS SELECT 
 1 AS `data_inspecao`,
 1 AS `turno`,
 1 AS `modelo`,
 1 AS `instance_id`,
 1 AS `numero_linha`,
 1 AS `nome_linha`,
 1 AS `lado`,
 1 AS `total_testado`,
 1 AS `total_aprovado`,
 1 AS `total_reprovado`,
 1 AS `eficiencia_percentual`,
 1 AS `confianca_media_percentual`,
 1 AS `tempo_medio_inspecao_ms`,
 1 AS `primeira_inspecao`,
 1 AS `ultima_inspecao`*/;
SET character_set_client = @saved_cs_client;

--
-- Temporary view structure for view `vw_dashboard_producao_horaria`
--

DROP TABLE IF EXISTS `vw_dashboard_producao_horaria`;
/*!50001 DROP VIEW IF EXISTS `vw_dashboard_producao_horaria`*/;
SET @saved_cs_client     = @@character_set_client;
/*!50503 SET character_set_client = utf8mb4 */;
/*!50001 CREATE VIEW `vw_dashboard_producao_horaria` AS SELECT 
 1 AS `data_inspecao`,
 1 AS `hora`,
 1 AS `turno`,
 1 AS `modelo`,
 1 AS `instance_id`,
 1 AS `numero_linha`,
 1 AS `nome_linha`,
 1 AS `lado`,
 1 AS `total_testado`,
 1 AS `total_aprovado`,
 1 AS `total_reprovado`,
 1 AS `eficiencia_percentual`,
 1 AS `confianca_media_percentual`,
 1 AS `tempo_medio_inspecao_ms`,
 1 AS `primeira_inspecao`,
 1 AS `ultima_inspecao`*/;
SET character_set_client = @saved_cs_client;

--
-- Temporary view structure for view `vw_dashboard_ultima_inspecao`
--

DROP TABLE IF EXISTS `vw_dashboard_ultima_inspecao`;
/*!50001 DROP VIEW IF EXISTS `vw_dashboard_ultima_inspecao`*/;
SET @saved_cs_client     = @@character_set_client;
/*!50503 SET character_set_client = utf8mb4 */;
/*!50001 CREATE VIEW `vw_dashboard_ultima_inspecao` AS SELECT 
 1 AS `id`,
 1 AS `item_id`,
 1 AS `track_id`,
 1 AS `timestamp_fim`,
 1 AS `data_inspecao`,
 1 AS `turno`,
 1 AS `resultado`,
 1 AS `capilar_result`,
 1 AS `confidence`,
 1 AS `inspection_duration_ms`,
 1 AS `failure_category`,
 1 AS `failure_reason`,
 1 AS `modelo`,
 1 AS `model_version`,
 1 AS `instance_id`,
 1 AS `line_number`,
 1 AS `line_name`,
 1 AS `side`,
 1 AS `camera_id`,
 1 AS `camera_index`,
 1 AS `operator_id`,
 1 AS `operator_name`,
 1 AS `machine_ip`,
 1 AS `evidence_path`,
 1 AS `source_mode`,
 1 AS `created_at`*/;
SET character_set_client = @saved_cs_client;

--
-- Temporary view structure for view `vw_dashboard_producao_por_lado`
--

DROP TABLE IF EXISTS `vw_dashboard_producao_por_lado`;
/*!50001 DROP VIEW IF EXISTS `vw_dashboard_producao_por_lado`*/;
SET @saved_cs_client     = @@character_set_client;
/*!50503 SET character_set_client = utf8mb4 */;
/*!50001 CREATE VIEW `vw_dashboard_producao_por_lado` AS SELECT 
 1 AS `data_inspecao`,
 1 AS `turno`,
 1 AS `modelo`,
 1 AS `lado`,
 1 AS `total_testado`,
 1 AS `total_aprovado`,
 1 AS `total_reprovado`,
 1 AS `eficiencia_percentual`,
 1 AS `confianca_media_percentual`,
 1 AS `primeira_inspecao`,
 1 AS `ultima_inspecao`*/;
SET character_set_client = @saved_cs_client;

--
-- Temporary view structure for view `vw_dashboard_modelos_criticos`
--

DROP TABLE IF EXISTS `vw_dashboard_modelos_criticos`;
/*!50001 DROP VIEW IF EXISTS `vw_dashboard_modelos_criticos`*/;
SET @saved_cs_client     = @@character_set_client;
/*!50503 SET character_set_client = utf8mb4 */;
/*!50001 CREATE VIEW `vw_dashboard_modelos_criticos` AS SELECT 
 1 AS `data_inspecao`,
 1 AS `turno`,
 1 AS `modelo`,
 1 AS `total_testado`,
 1 AS `total_aprovado`,
 1 AS `total_reprovado`,
 1 AS `eficiencia_percentual`,
 1 AS `taxa_reprovacao_percentual`,
 1 AS `confianca_media_percentual`,
 1 AS `primeira_inspecao`,
 1 AS `ultima_inspecao`*/;
SET character_set_client = @saved_cs_client;

--
-- Temporary view structure for view `vw_dashboard_motivos_reprovacao`
--

DROP TABLE IF EXISTS `vw_dashboard_motivos_reprovacao`;
/*!50001 DROP VIEW IF EXISTS `vw_dashboard_motivos_reprovacao`*/;
SET @saved_cs_client     = @@character_set_client;
/*!50503 SET character_set_client = utf8mb4 */;
/*!50001 CREATE VIEW `vw_dashboard_motivos_reprovacao` AS SELECT 
 1 AS `data_inspecao`,
 1 AS `turno`,
 1 AS `modelo`,
 1 AS `instance_id`,
 1 AS `numero_linha`,
 1 AS `nome_linha`,
 1 AS `lado`,
 1 AS `categoria_falha`,
 1 AS `motivo_falha`,
 1 AS `total_reprovado`,
 1 AS `confianca_media_percentual`,
 1 AS `tempo_medio_inspecao_ms`,
 1 AS `primeira_ocorrencia`,
 1 AS `ultima_ocorrencia`*/;
SET character_set_client = @saved_cs_client;

--
-- Final view structure for view `vw_dashboard_resumo_inspecoes`
--

/*!50001 DROP VIEW IF EXISTS `vw_dashboard_resumo_inspecoes`*/;
/*!50001 SET @saved_cs_client          = @@character_set_client */;
/*!50001 SET @saved_cs_results         = @@character_set_results */;
/*!50001 SET @saved_col_connection     = @@collation_connection */;
/*!50001 SET character_set_client      = latin1 */;
/*!50001 SET character_set_results     = latin1 */;
/*!50001 SET collation_connection      = latin1_swedish_ci */;
/*!50001 CREATE ALGORITHM=UNDEFINED */
/*!50013 DEFINER=`root`@`localhost` SQL SECURITY DEFINER */
/*!50001 VIEW `vw_dashboard_resumo_inspecoes` AS select cast(`inspections`.`timestamp_fim` as date) AS `data_inspecao`,`inspections`.`turno` AS `turno`,coalesce(`inspections`.`model_name`,'SEM_MODELO') AS `modelo`,`inspections`.`instance_id` AS `instance_id`,coalesce(`inspections`.`line_number`,0) AS `numero_linha`,coalesce(`inspections`.`line_name`,`inspections`.`instance_id`) AS `nome_linha`,coalesce(`inspections`.`side`,'SEM_LADO') AS `lado`,count(0) AS `total_testado`,sum((case when (`inspections`.`resultado` = 'APROVADO') then 1 else 0 end)) AS `total_aprovado`,sum((case when (`inspections`.`resultado` = 'REPROVADO') then 1 else 0 end)) AS `total_reprovado`,round(((sum((case when (`inspections`.`resultado` = 'APROVADO') then 1 else 0 end)) / nullif(count(0),0)) * 100),2) AS `eficiencia_percentual`,round((avg(`inspections`.`confidence`) * 100),2) AS `confianca_media_percentual`,round(avg(`inspections`.`inspection_duration_ms`),2) AS `tempo_medio_inspecao_ms`,min(`inspections`.`timestamp_fim`) AS `primeira_inspecao`,max(`inspections`.`timestamp_fim`) AS `ultima_inspecao` from `inspections` where (`inspections`.`resultado` in ('APROVADO','REPROVADO')) group by cast(`inspections`.`timestamp_fim` as date),`inspections`.`turno`,coalesce(`inspections`.`model_name`,'SEM_MODELO'),`inspections`.`instance_id`,coalesce(`inspections`.`line_number`,0),coalesce(`inspections`.`line_name`,`inspections`.`instance_id`),coalesce(`inspections`.`side`,'SEM_LADO') */;
/*!50001 SET character_set_client      = @saved_cs_client */;
/*!50001 SET character_set_results     = @saved_cs_results */;
/*!50001 SET collation_connection      = @saved_col_connection */;

--
-- Final view structure for view `vw_dashboard_producao_horaria`
--

/*!50001 DROP VIEW IF EXISTS `vw_dashboard_producao_horaria`*/;
/*!50001 SET @saved_cs_client          = @@character_set_client */;
/*!50001 SET @saved_cs_results         = @@character_set_results */;
/*!50001 SET @saved_col_connection     = @@collation_connection */;
/*!50001 SET character_set_client      = latin1 */;
/*!50001 SET character_set_results     = latin1 */;
/*!50001 SET collation_connection      = latin1_swedish_ci */;
/*!50001 CREATE ALGORITHM=UNDEFINED */
/*!50013 DEFINER=`root`@`localhost` SQL SECURITY DEFINER */
/*!50001 VIEW `vw_dashboard_producao_horaria` AS select cast(`inspections`.`timestamp_fim` as date) AS `data_inspecao`,date_format(`inspections`.`timestamp_fim`,'%H:00') AS `hora`,`inspections`.`turno` AS `turno`,coalesce(`inspections`.`model_name`,'SEM_MODELO') AS `modelo`,`inspections`.`instance_id` AS `instance_id`,coalesce(`inspections`.`line_number`,0) AS `numero_linha`,coalesce(`inspections`.`line_name`,`inspections`.`instance_id`) AS `nome_linha`,coalesce(`inspections`.`side`,'SEM_LADO') AS `lado`,count(0) AS `total_testado`,sum((case when (`inspections`.`resultado` = 'APROVADO') then 1 else 0 end)) AS `total_aprovado`,sum((case when (`inspections`.`resultado` = 'REPROVADO') then 1 else 0 end)) AS `total_reprovado`,round(((sum((case when (`inspections`.`resultado` = 'APROVADO') then 1 else 0 end)) / nullif(count(0),0)) * 100),2) AS `eficiencia_percentual`,round((avg(`inspections`.`confidence`) * 100),2) AS `confianca_media_percentual`,round(avg(`inspections`.`inspection_duration_ms`),2) AS `tempo_medio_inspecao_ms`,min(`inspections`.`timestamp_fim`) AS `primeira_inspecao`,max(`inspections`.`timestamp_fim`) AS `ultima_inspecao` from `inspections` where (`inspections`.`resultado` in ('APROVADO','REPROVADO')) group by cast(`inspections`.`timestamp_fim` as date),date_format(`inspections`.`timestamp_fim`,'%H:00'),`inspections`.`turno`,coalesce(`inspections`.`model_name`,'SEM_MODELO'),`inspections`.`instance_id`,coalesce(`inspections`.`line_number`,0),coalesce(`inspections`.`line_name`,`inspections`.`instance_id`),coalesce(`inspections`.`side`,'SEM_LADO') */;
/*!50001 SET character_set_client      = @saved_cs_client */;
/*!50001 SET character_set_results     = @saved_cs_results */;
/*!50001 SET collation_connection      = @saved_col_connection */;

--
-- Final view structure for view `vw_dashboard_ultima_inspecao`
--

/*!50001 DROP VIEW IF EXISTS `vw_dashboard_ultima_inspecao`*/;
/*!50001 SET @saved_cs_client          = @@character_set_client */;
/*!50001 SET @saved_cs_results         = @@character_set_results */;
/*!50001 SET @saved_col_connection     = @@collation_connection */;
/*!50001 SET character_set_client      = latin1 */;
/*!50001 SET character_set_results     = latin1 */;
/*!50001 SET collation_connection      = latin1_swedish_ci */;
/*!50001 CREATE ALGORITHM=UNDEFINED */
/*!50013 DEFINER=`root`@`localhost` SQL SECURITY DEFINER */
/*!50001 VIEW `vw_dashboard_ultima_inspecao` AS select `i`.`id` AS `id`,`i`.`item_id` AS `item_id`,`i`.`track_id` AS `track_id`,`i`.`timestamp_fim` AS `timestamp_fim`,cast(`i`.`timestamp_fim` as date) AS `data_inspecao`,`i`.`turno` AS `turno`,`i`.`resultado` AS `resultado`,`i`.`capilar_result` AS `capilar_result`,`i`.`confidence` AS `confidence`,`i`.`inspection_duration_ms` AS `inspection_duration_ms`,`i`.`failure_category` AS `failure_category`,`i`.`failure_reason` AS `failure_reason`,`i`.`model_name` AS `modelo`,`i`.`model_version` AS `model_version`,`i`.`instance_id` AS `instance_id`,`i`.`line_number` AS `line_number`,`i`.`line_name` AS `line_name`,`i`.`side` AS `side`,`i`.`camera_id` AS `camera_id`,`i`.`camera_index` AS `camera_index`,`i`.`operator_id` AS `operator_id`,`i`.`operator_name` AS `operator_name`,`i`.`machine_ip` AS `machine_ip`,`i`.`evidence_path` AS `evidence_path`,`i`.`source_mode` AS `source_mode`,`i`.`created_at` AS `created_at` from (`inspections` `i` join (select `inspections`.`instance_id` AS `instance_id`,max(`inspections`.`id`) AS `ultimo_id` from `inspections` where (`inspections`.`resultado` in ('APROVADO','REPROVADO')) group by `inspections`.`instance_id`) `ultimas` on((`ultimas`.`ultimo_id` = `i`.`id`))) */;
/*!50001 SET character_set_client      = @saved_cs_client */;
/*!50001 SET character_set_results     = @saved_cs_results */;
/*!50001 SET collation_connection      = @saved_col_connection */;

--
-- Final view structure for view `vw_dashboard_producao_por_lado`
--

/*!50001 DROP VIEW IF EXISTS `vw_dashboard_producao_por_lado`*/;
/*!50001 SET @saved_cs_client          = @@character_set_client */;
/*!50001 SET @saved_cs_results         = @@character_set_results */;
/*!50001 SET @saved_col_connection     = @@collation_connection */;
/*!50001 SET character_set_client      = latin1 */;
/*!50001 SET character_set_results     = latin1 */;
/*!50001 SET collation_connection      = latin1_swedish_ci */;
/*!50001 CREATE ALGORITHM=UNDEFINED */
/*!50013 DEFINER=`root`@`localhost` SQL SECURITY DEFINER */
/*!50001 VIEW `vw_dashboard_producao_por_lado` AS select cast(`inspections`.`timestamp_fim` as date) AS `data_inspecao`,`inspections`.`turno` AS `turno`,coalesce(`inspections`.`model_name`,'SEM_MODELO') AS `modelo`,coalesce(`inspections`.`side`,'SEM_LADO') AS `lado`,count(0) AS `total_testado`,sum((case when (`inspections`.`resultado` = 'APROVADO') then 1 else 0 end)) AS `total_aprovado`,sum((case when (`inspections`.`resultado` = 'REPROVADO') then 1 else 0 end)) AS `total_reprovado`,round(((sum((case when (`inspections`.`resultado` = 'APROVADO') then 1 else 0 end)) / nullif(count(0),0)) * 100),2) AS `eficiencia_percentual`,round((avg(`inspections`.`confidence`) * 100),2) AS `confianca_media_percentual`,min(`inspections`.`timestamp_fim`) AS `primeira_inspecao`,max(`inspections`.`timestamp_fim`) AS `ultima_inspecao` from `inspections` where (`inspections`.`resultado` in ('APROVADO','REPROVADO')) group by cast(`inspections`.`timestamp_fim` as date),`inspections`.`turno`,coalesce(`inspections`.`model_name`,'SEM_MODELO'),coalesce(`inspections`.`side`,'SEM_LADO') */;
/*!50001 SET character_set_client      = @saved_cs_client */;
/*!50001 SET character_set_results     = @saved_cs_results */;
/*!50001 SET collation_connection      = @saved_col_connection */;

--
-- Final view structure for view `vw_dashboard_modelos_criticos`
--

/*!50001 DROP VIEW IF EXISTS `vw_dashboard_modelos_criticos`*/;
/*!50001 SET @saved_cs_client          = @@character_set_client */;
/*!50001 SET @saved_cs_results         = @@character_set_results */;
/*!50001 SET @saved_col_connection     = @@collation_connection */;
/*!50001 SET character_set_client      = latin1 */;
/*!50001 SET character_set_results     = latin1 */;
/*!50001 SET collation_connection      = latin1_swedish_ci */;
/*!50001 CREATE ALGORITHM=UNDEFINED */
/*!50013 DEFINER=`root`@`localhost` SQL SECURITY DEFINER */
/*!50001 VIEW `vw_dashboard_modelos_criticos` AS select cast(`inspections`.`timestamp_fim` as date) AS `data_inspecao`,`inspections`.`turno` AS `turno`,coalesce(`inspections`.`model_name`,'SEM_MODELO') AS `modelo`,count(0) AS `total_testado`,sum((case when (`inspections`.`resultado` = 'APROVADO') then 1 else 0 end)) AS `total_aprovado`,sum((case when (`inspections`.`resultado` = 'REPROVADO') then 1 else 0 end)) AS `total_reprovado`,round(((sum((case when (`inspections`.`resultado` = 'APROVADO') then 1 else 0 end)) / nullif(count(0),0)) * 100),2) AS `eficiencia_percentual`,round(((sum((case when (`inspections`.`resultado` = 'REPROVADO') then 1 else 0 end)) / nullif(count(0),0)) * 100),2) AS `taxa_reprovacao_percentual`,round((avg(`inspections`.`confidence`) * 100),2) AS `confianca_media_percentual`,min(`inspections`.`timestamp_fim`) AS `primeira_inspecao`,max(`inspections`.`timestamp_fim`) AS `ultima_inspecao` from `inspections` where (`inspections`.`resultado` in ('APROVADO','REPROVADO')) group by cast(`inspections`.`timestamp_fim` as date),`inspections`.`turno`,coalesce(`inspections`.`model_name`,'SEM_MODELO') */;
/*!50001 SET character_set_client      = @saved_cs_client */;
/*!50001 SET character_set_results     = @saved_cs_results */;
/*!50001 SET collation_connection      = @saved_col_connection */;

--
-- Final view structure for view `vw_dashboard_motivos_reprovacao`
--

/*!50001 DROP VIEW IF EXISTS `vw_dashboard_motivos_reprovacao`*/;
/*!50001 SET @saved_cs_client          = @@character_set_client */;
/*!50001 SET @saved_cs_results         = @@character_set_results */;
/*!50001 SET @saved_col_connection     = @@collation_connection */;
/*!50001 SET character_set_client      = latin1 */;
/*!50001 SET character_set_results     = latin1 */;
/*!50001 SET collation_connection      = latin1_swedish_ci */;
/*!50001 CREATE ALGORITHM=UNDEFINED */
/*!50013 DEFINER=`root`@`localhost` SQL SECURITY DEFINER */
/*!50001 VIEW `vw_dashboard_motivos_reprovacao` AS select cast(`inspections`.`timestamp_fim` as date) AS `data_inspecao`,`inspections`.`turno` AS `turno`,coalesce(`inspections`.`model_name`,'SEM_MODELO') AS `modelo`,`inspections`.`instance_id` AS `instance_id`,coalesce(`inspections`.`line_number`,0) AS `numero_linha`,coalesce(`inspections`.`line_name`,`inspections`.`instance_id`) AS `nome_linha`,coalesce(`inspections`.`side`,'SEM_LADO') AS `lado`,coalesce(`inspections`.`failure_category`,'SEM_CATEGORIA') AS `categoria_falha`,coalesce(nullif(trim(`inspections`.`failure_reason`),''),'SEM_MOTIVO_INFORMADO') AS `motivo_falha`,count(0) AS `total_reprovado`,round((avg(`inspections`.`confidence`) * 100),2) AS `confianca_media_percentual`,round(avg(`inspections`.`inspection_duration_ms`),2) AS `tempo_medio_inspecao_ms`,min(`inspections`.`timestamp_fim`) AS `primeira_ocorrencia`,max(`inspections`.`timestamp_fim`) AS `ultima_ocorrencia` from `inspections` where (`inspections`.`resultado` = 'REPROVADO') group by cast(`inspections`.`timestamp_fim` as date),`inspections`.`turno`,coalesce(`inspections`.`model_name`,'SEM_MODELO'),`inspections`.`instance_id`,coalesce(`inspections`.`line_number`,0),coalesce(`inspections`.`line_name`,`inspections`.`instance_id`),coalesce(`inspections`.`side`,'SEM_LADO'),coalesce(`inspections`.`failure_category`,'SEM_CATEGORIA'),coalesce(nullif(trim(`inspections`.`failure_reason`),''),'SEM_MOTIVO_INFORMADO') */;
/*!50001 SET character_set_client      = @saved_cs_client */;
/*!50001 SET character_set_results     = @saved_cs_results */;
/*!50001 SET collation_connection      = @saved_col_connection */;
/*!40103 SET TIME_ZONE=@OLD_TIME_ZONE */;

/*!40101 SET SQL_MODE=@OLD_SQL_MODE */;
/*!40014 SET FOREIGN_KEY_CHECKS=@OLD_FOREIGN_KEY_CHECKS */;
/*!40014 SET UNIQUE_CHECKS=@OLD_UNIQUE_CHECKS */;
/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40101 SET CHARACTER_SET_RESULTS=@OLD_CHARACTER_SET_RESULTS */;
/*!40101 SET COLLATION_CONNECTION=@OLD_COLLATION_CONNECTION */;
/*!40111 SET SQL_NOTES=@OLD_SQL_NOTES */;

-- Dump completed on 2026-07-24 15:53:03
