# -*- coding: utf-8 -*-
"""
ETL PYTHON - IA generative et performance academique
====================================================
Alternative complete a SSIS, pour SQL Server local sous Windows.

1) Place ce fichier a cote de :
   - enquete_2023_2024.xlsx    [vague 2023-2024]
   - enquete_2024_2025.xlsx    [vague 2024-2025]
2) Ouvre PowerShell dans ce dossier, puis :
   py -m pip install pyodbc
   py ETL_Python_IA_Performance.py

Le script :
 - lit les deux vrais XLSX sans pandas ni openpyxl ;
 - nettoie, harmonise et convertit les reponses en 2 fichiers CSV ;
 - cree les tables et procedures sur SQL Server ;
 - charge les donnees via pyodbc (sans SSIS, ni BULK INSERT) ;
 - valide le nombre de reponses et les notes ;
 - genere le rapport de transformations et d'execution dans data/.

Options :
 py ETL_Python_IA_Performance.py --prepare-only
 py ETL_Python_IA_Performance.py --server SARRA
 py ETL_Python_IA_Performance.py --skip-prep
 py ETL_Python_IA_Performance.py --source-dir "C:\\Users\\VotreNom\\Downloads"

IMPORTANT : Utilise l'amelioration des notes declaree (Q27b), pas les notes reelles.
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

DATABASE = 'IA_Performance_DW_Finale'
EXPECTED_TOTAL = 46181
EXPECTED_USERS = 35703
EXPECTED_PERFORMANCE = 30197

SOURCES = [
    ('enquete_2023_2024.xlsx', '2023-2024', 'enquete_2023_2024'),
    ('enquete_2024_2025.xlsx', '2024-2025', 'enquete_2024_2025'),
]
MAIN_HEADER = [
    'AcademicYear', 'SourceExcelRow', 'SourceResponseID', 'Citizenship',
    'StudyCountry', 'Age', 'StudyLevelCode', 'StudyFieldCode',
    'LearningModeCode', 'UsedChatGPT', 'UsageFrequency', 'PerformanceScore',
    'MotivationScore', 'AILiteracyScore', 'CriticalThinkingScore', 'SurveyLanguage',
]
LABELS = {
    'Q1': 'Citoyennete', 'Q3': 'Age', 'Q4': 'Pays etudes',
    'Q8': 'Niveau etudes', 'Q10': 'Domaine etudes',
    'Q11': 'Mode apprentissage',
    'Q13': 'ChatGPT utilise (2023-2024: 1=oui, 2=non)',
    'Q13a': 'ChatGPT utilise (2024-2025: 1=oui, 0=non)',
    'Q15': 'Frequence generale',
    'Q27b': 'Amelioration des notes declaree',
    'Q26f': 'Motivation a etudier',
    'Q29e': 'Pensee critique', 'Q29i': 'AI literacy',
    'source': 'Langue de reponse',
}

NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
SQL_INSTALLATION = r"""
/*
Entrepot IA & performance academique.
Modele simplifie sans BridgeStudentUsage ni donnees detaillees Q18.
Dimensions de reference en Type 0/Type 1, faits incrementaux avec audit.
*/
IF DB_ID(N'IA_Performance_DW_Finale') IS NULL CREATE DATABASE IA_Performance_DW_Finale;
GO
USE IA_Performance_DW_Finale;
GO
IF SCHEMA_ID(N'stg') IS NULL EXEC(N'CREATE SCHEMA stg');
IF SCHEMA_ID(N'dwh') IS NULL EXEC(N'CREATE SCHEMA dwh');
IF SCHEMA_ID(N'etl') IS NULL EXEC(N'CREATE SCHEMA etl');
GO
-- Migration de l'ancien modele : suppression explicite de la branche Q18.
DROP PROCEDURE IF EXISTS etl.usp_ImportUsageCsv;
DROP TABLE IF EXISTS dwh.BridgeStudentUsage;
DROP TABLE IF EXISTS dwh.DimUsageType;
DROP TABLE IF EXISTS stg.UsageImport;
IF OBJECT_ID(N'etl.FileConfig',N'U') IS NOT NULL
 EXEC(N'DELETE FROM etl.FileConfig WHERE ConfigKey IN (''usage_2023'',''usage_2024'')');
GO
IF OBJECT_ID(N'stg.SurveyImport',N'U') IS NULL
CREATE TABLE stg.SurveyImport (
 AcademicYear NVARCHAR(9) NULL,
 SourceExcelRow NVARCHAR(15) NULL,
 SourceResponseID NVARCHAR(45) NULL,
 Citizenship NVARCHAR(300) NULL,
 StudyCountry NVARCHAR(300) NULL,
 Age NVARCHAR(15) NULL,
 StudyLevelCode NVARCHAR(15) NULL,
 StudyFieldCode NVARCHAR(15) NULL,
 LearningModeCode NVARCHAR(15) NULL,
 UsedChatGPT NVARCHAR(10) NULL,
 UsageFrequency NVARCHAR(10) NULL,
 PerformanceScore NVARCHAR(10) NULL,
 MotivationScore NVARCHAR(10) NULL,
 AILiteracyScore NVARCHAR(10) NULL,
 CriticalThinkingScore NVARCHAR(10) NULL,
 SurveyLanguage NVARCHAR(10) NULL
);
GO
IF OBJECT_ID(N'dwh.DimYear',N'U') IS NULL
CREATE TABLE dwh.DimYear (
 YearKey INT NOT NULL PRIMARY KEY,
 AcademicYear NVARCHAR(9) NOT NULL UNIQUE
);
GO
IF OBJECT_ID(N'dwh.DimCountry',N'U') IS NULL
CREATE TABLE dwh.DimCountry (
 CountryKey INT IDENTITY(1,1) PRIMARY KEY,
 CountryName NVARCHAR(300) NOT NULL UNIQUE
);
GO
IF OBJECT_ID(N'dwh.DimStudyLevel',N'U') IS NULL
CREATE TABLE dwh.DimStudyLevel (
 LevelKey TINYINT NOT NULL PRIMARY KEY,
 LevelName NVARCHAR(90) NOT NULL
);
GO
IF OBJECT_ID(N'dwh.DimStudyField',N'U') IS NULL
CREATE TABLE dwh.DimStudyField (
 FieldKey TINYINT NOT NULL PRIMARY KEY,
 FieldName NVARCHAR(110) NOT NULL
);
GO
IF OBJECT_ID(N'dwh.DimLearningMode',N'U') IS NULL
CREATE TABLE dwh.DimLearningMode (
 ModeKey TINYINT NOT NULL PRIMARY KEY,
 ModeName NVARCHAR(90) NOT NULL
);
GO
IF OBJECT_ID(N'dwh.FactStudentSurvey',N'U') IS NULL
CREATE TABLE dwh.FactStudentSurvey (
 SurveyKey BIGINT NOT NULL PRIMARY KEY,
 SourceResponseID NVARCHAR(45) NOT NULL UNIQUE,
 SourceExcelRow INT NOT NULL,
 YearKey INT NOT NULL REFERENCES dwh.DimYear(YearKey),
 CountryKey INT NOT NULL REFERENCES dwh.DimCountry(CountryKey),
 StudyLevelKey TINYINT NOT NULL REFERENCES dwh.DimStudyLevel(LevelKey),
 StudyFieldKey TINYINT NOT NULL REFERENCES dwh.DimStudyField(FieldKey),
 LearningModeKey TINYINT NOT NULL REFERENCES dwh.DimLearningMode(ModeKey),
 Citizenship NVARCHAR(300) NULL,
 Age TINYINT NULL,
 UsedChatGPT BIT NULL,
 UsageFrequency TINYINT NULL,
 PerformanceScore TINYINT NULL,
 PerformanceClass NVARCHAR(9) NULL,
 MotivationScore TINYINT NULL,
 AILiteracyScore TINYINT NULL,
 CriticalThinkingScore TINYINT NULL,
 SurveyLanguage VARCHAR(2) NULL,
 CONSTRAINT UQ_Fact_Wave_Row UNIQUE(YearKey,SourceExcelRow),
 CONSTRAINT CK_Fact_Performance CHECK (PerformanceScore IS NULL OR PerformanceScore BETWEEN 1 AND 5),
 CONSTRAINT CK_Fact_Frequency CHECK (UsageFrequency IS NULL OR UsageFrequency BETWEEN 1 AND 5)
);
GO
-- Avant chaque correction, l'ancienne version complete du fait est copiee ici.
IF OBJECT_ID(N'etl.FactSurveyRevision',N'U') IS NULL
CREATE TABLE etl.FactSurveyRevision (
 RevisionID BIGINT IDENTITY(1,1) PRIMARY KEY,
 RevisionUTC DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
 RevisionReason VARCHAR(30) NOT NULL DEFAULT 'SOURCE_CORRECTION',
 SurveyKey BIGINT NOT NULL,
 SourceResponseID NVARCHAR(45) NOT NULL,
 SourceExcelRow INT NOT NULL,
 YearKey INT NOT NULL,
 CountryKey INT NOT NULL,
 StudyLevelKey TINYINT NOT NULL,
 StudyFieldKey TINYINT NOT NULL,
 LearningModeKey TINYINT NOT NULL,
 Citizenship NVARCHAR(300) NULL,
 Age TINYINT NULL,
 UsedChatGPT BIT NULL,
 UsageFrequency TINYINT NULL,
 PerformanceScore TINYINT NULL,
 PerformanceClass NVARCHAR(9) NULL,
 MotivationScore TINYINT NULL,
 AILiteracyScore TINYINT NULL,
 CriticalThinkingScore TINYINT NULL,
 SurveyLanguage VARCHAR(2) NULL
);
GO
IF OBJECT_ID(N'etl.LoadHistory',N'U') IS NULL
CREATE TABLE etl.LoadHistory (
 LoadID INT IDENTITY(1,1) PRIMARY KEY,
 LoadedUTC DATETIME2 NOT NULL DEFAULT SYSUTCDATETIME(),
 SurveyStaged INT NOT NULL,
 SurveyInserted INT NOT NULL DEFAULT 0,
 SurveyUpdated INT NOT NULL DEFAULT 0,
 SurveyLoaded INT NOT NULL,
 QualityStatus VARCHAR(10) NOT NULL
);
GO
IF COL_LENGTH('etl.LoadHistory','UsageStaged') IS NOT NULL
 ALTER TABLE etl.LoadHistory DROP COLUMN UsageStaged;
IF COL_LENGTH('etl.LoadHistory','UsageLoaded') IS NOT NULL
 ALTER TABLE etl.LoadHistory DROP COLUMN UsageLoaded;
IF COL_LENGTH('etl.LoadHistory','SurveyInserted') IS NULL
 ALTER TABLE etl.LoadHistory ADD SurveyInserted INT NOT NULL
  CONSTRAINT DF_LoadHistory_SurveyInserted DEFAULT 0;
IF COL_LENGTH('etl.LoadHistory','SurveyUpdated') IS NULL
 ALTER TABLE etl.LoadHistory ADD SurveyUpdated INT NOT NULL
  CONSTRAINT DF_LoadHistory_SurveyUpdated DEFAULT 0;
GO
-- Type 0 : une annee deja connue n'est jamais reecrite.
MERGE dwh.DimYear AS t
USING (VALUES (2023,N'2023-2024'),(2024,N'2024-2025')) AS s(k,v)
ON t.YearKey=s.k
WHEN NOT MATCHED THEN INSERT(YearKey,AcademicYear) VALUES(s.k,s.v);
GO
-- Type 1 : une correction de libelle remplace le libelle courant.
MERGE dwh.DimStudyLevel AS t
USING (VALUES
 (0,N'Non renseigne'),(1,N'Licence / Bachelor'),(2,N'Master'),(3,N'Doctorat')
) s(k,v)
ON t.LevelKey=s.k
WHEN MATCHED AND t.LevelName<>s.v THEN UPDATE SET LevelName=s.v
WHEN NOT MATCHED THEN INSERT(LevelKey,LevelName) VALUES(s.k,s.v);
GO
MERGE dwh.DimStudyField AS t
USING (VALUES
 (0,N'Non renseigne'),(1,N'Arts et sciences humaines'),(2,N'Sciences sociales'),
 (3,N'Sciences appliquees'),(4,N'Sciences naturelles et du vivant')
) s(k,v)
ON t.FieldKey=s.k
WHEN MATCHED AND t.FieldName<>s.v THEN UPDATE SET FieldName=s.v
WHEN NOT MATCHED THEN INSERT(FieldKey,FieldName) VALUES(s.k,s.v);
GO
MERGE dwh.DimLearningMode AS t
USING (VALUES
 (0,N'Non renseigne'),(1,N'Presentiel'),(2,N'En ligne'),(3,N'Hybride')
) s(k,v)
ON t.ModeKey=s.k
WHEN MATCHED AND t.ModeName<>s.v THEN UPDATE SET ModeName=s.v
WHEN NOT MATCHED THEN INSERT(ModeKey,ModeName) VALUES(s.k,s.v);
GO
CREATE OR ALTER PROCEDURE etl.usp_ResetStaging AS
BEGIN
 SET NOCOUNT ON;
 TRUNCATE TABLE stg.SurveyImport;
END;
GO
CREATE OR ALTER PROCEDURE etl.usp_TransformLoad AS
BEGIN
 SET NOCOUNT ON;
 SET XACT_ABORT ON;
 IF (SELECT COUNT_BIG(*) FROM stg.SurveyImport) <> 46181
  THROW 51001,'Reponses inattendues : attendu 46181',1;
 IF EXISTS (
  SELECT AcademicYear,SourceExcelRow FROM stg.SurveyImport
  GROUP BY AcademicYear,SourceExcelRow HAVING COUNT(*)>1
 ) THROW 51002,'Identifiants de source repetes',1;
 IF EXISTS (
  SELECT 1 FROM stg.SurveyImport
  WHERE AcademicYear NOT IN ('2023-2024','2024-2025')
     OR TRY_CONVERT(INT,SourceExcelRow) IS NULL
 ) THROW 51003,'Annee ou numero de ligne invalide',1;

 BEGIN TRY
  BEGIN TRAN;

  INSERT INTO dwh.DimCountry(CountryName)
  SELECT DISTINCT x.StudyCountry
  FROM (
   SELECT COALESCE(NULLIF(LTRIM(RTRIM(StudyCountry)),N''),N'Non renseigne') StudyCountry
   FROM stg.SurveyImport
  ) x
  WHERE NOT EXISTS (
   SELECT 1 FROM dwh.DimCountry c WHERE c.CountryName=x.StudyCountry
  );

  SELECT
   CONVERT(BIGINT,CASE WHEN s.AcademicYear='2023-2024' THEN 2023000000
                       ELSE 2024000000 END)+TRY_CONVERT(INT,s.SourceExcelRow) SurveyKey,
   s.SourceResponseID,
   TRY_CONVERT(INT,s.SourceExcelRow) SourceExcelRow,
   CASE WHEN s.AcademicYear='2023-2024' THEN 2023 ELSE 2024 END YearKey,
   c.CountryKey,
   CASE WHEN TRY_CONVERT(TINYINT,s.StudyLevelCode) IN (1,2,3)
        THEN TRY_CONVERT(TINYINT,s.StudyLevelCode) ELSE 0 END StudyLevelKey,
   CASE WHEN TRY_CONVERT(TINYINT,s.StudyFieldCode) IN (1,2,3,4)
        THEN TRY_CONVERT(TINYINT,s.StudyFieldCode) ELSE 0 END StudyFieldKey,
   CASE WHEN TRY_CONVERT(TINYINT,s.LearningModeCode) IN (1,2,3)
        THEN TRY_CONVERT(TINYINT,s.LearningModeCode) ELSE 0 END LearningModeKey,
   NULLIF(s.Citizenship,N'') Citizenship,
   CASE WHEN TRY_CONVERT(INT,s.Age) BETWEEN 18 AND 100
        THEN TRY_CONVERT(TINYINT,s.Age) ELSE NULL END Age,
   CASE WHEN s.UsedChatGPT='1' THEN CONVERT(BIT,1)
        WHEN s.UsedChatGPT='0' THEN CONVERT(BIT,0) ELSE NULL END UsedChatGPT,
   CASE WHEN s.UsedChatGPT='1' AND TRY_CONVERT(TINYINT,s.UsageFrequency) BETWEEN 1 AND 5
        THEN TRY_CONVERT(TINYINT,s.UsageFrequency) ELSE NULL END UsageFrequency,
   CASE WHEN s.UsedChatGPT='1' AND TRY_CONVERT(TINYINT,s.PerformanceScore) BETWEEN 1 AND 5
        THEN TRY_CONVERT(TINYINT,s.PerformanceScore) ELSE NULL END PerformanceScore,
   CASE WHEN s.UsedChatGPT='1' AND TRY_CONVERT(TINYINT,s.PerformanceScore) IN (1,2)
        THEN N'Faible'
        WHEN s.UsedChatGPT='1' AND TRY_CONVERT(TINYINT,s.PerformanceScore)=3
        THEN N'Moyenne'
        WHEN s.UsedChatGPT='1' AND TRY_CONVERT(TINYINT,s.PerformanceScore) IN (4,5)
        THEN N'Élevée' ELSE NULL END PerformanceClass,
   CASE WHEN s.UsedChatGPT='1' AND TRY_CONVERT(TINYINT,s.MotivationScore) BETWEEN 1 AND 5
        THEN TRY_CONVERT(TINYINT,s.MotivationScore) ELSE NULL END MotivationScore,
   CASE WHEN s.UsedChatGPT='1' AND TRY_CONVERT(TINYINT,s.AILiteracyScore) BETWEEN 1 AND 5
        THEN TRY_CONVERT(TINYINT,s.AILiteracyScore) ELSE NULL END AILiteracyScore,
   CASE WHEN s.UsedChatGPT='1' AND TRY_CONVERT(TINYINT,s.CriticalThinkingScore) BETWEEN 1 AND 5
        THEN TRY_CONVERT(TINYINT,s.CriticalThinkingScore) ELSE NULL END CriticalThinkingScore,
   CASE WHEN s.SurveyLanguage IN ('EN','ES','AR','TR','IT','JP','HE')
        THEN s.SurveyLanguage ELSE NULL END SurveyLanguage
  INTO #Clean
  FROM stg.SurveyImport s
  JOIN dwh.DimCountry c
   ON c.CountryName=COALESCE(NULLIF(LTRIM(RTRIM(s.StudyCountry)),N''),N'Non renseigne');

  -- SCD-like pour une correction de fait : sauvegarder avant de modifier.
  INSERT INTO etl.FactSurveyRevision(
   SurveyKey,SourceResponseID,SourceExcelRow,YearKey,CountryKey,
   StudyLevelKey,StudyFieldKey,LearningModeKey,Citizenship,Age,
   UsedChatGPT,UsageFrequency,PerformanceScore,PerformanceClass,
   MotivationScore,AILiteracyScore,CriticalThinkingScore,SurveyLanguage
  )
  SELECT
   f.SurveyKey,f.SourceResponseID,f.SourceExcelRow,f.YearKey,f.CountryKey,
   f.StudyLevelKey,f.StudyFieldKey,f.LearningModeKey,f.Citizenship,f.Age,
   f.UsedChatGPT,f.UsageFrequency,f.PerformanceScore,f.PerformanceClass,
   f.MotivationScore,f.AILiteracyScore,f.CriticalThinkingScore,f.SurveyLanguage
  FROM dwh.FactStudentSurvey f
  JOIN #Clean c ON c.SourceResponseID=f.SourceResponseID
  WHERE EXISTS (
   SELECT f.SourceExcelRow,f.YearKey,f.CountryKey,f.StudyLevelKey,f.StudyFieldKey,
          f.LearningModeKey,f.Citizenship,f.Age,f.UsedChatGPT,f.UsageFrequency,
          f.PerformanceScore,f.PerformanceClass,f.MotivationScore,
          f.AILiteracyScore,f.CriticalThinkingScore,f.SurveyLanguage
   EXCEPT
   SELECT c.SourceExcelRow,c.YearKey,c.CountryKey,c.StudyLevelKey,c.StudyFieldKey,
          c.LearningModeKey,c.Citizenship,c.Age,c.UsedChatGPT,c.UsageFrequency,
          c.PerformanceScore,c.PerformanceClass,c.MotivationScore,
          c.AILiteracyScore,c.CriticalThinkingScore,c.SurveyLanguage
  );
  DECLARE @updated INT=@@ROWCOUNT;

  UPDATE f SET
   SourceExcelRow=c.SourceExcelRow,YearKey=c.YearKey,CountryKey=c.CountryKey,
   StudyLevelKey=c.StudyLevelKey,StudyFieldKey=c.StudyFieldKey,
   LearningModeKey=c.LearningModeKey,Citizenship=c.Citizenship,Age=c.Age,
   UsedChatGPT=c.UsedChatGPT,UsageFrequency=c.UsageFrequency,
   PerformanceScore=c.PerformanceScore,PerformanceClass=c.PerformanceClass,
   MotivationScore=c.MotivationScore,AILiteracyScore=c.AILiteracyScore,
   CriticalThinkingScore=c.CriticalThinkingScore,SurveyLanguage=c.SurveyLanguage
  FROM dwh.FactStudentSurvey f
  JOIN #Clean c ON c.SourceResponseID=f.SourceResponseID
  WHERE EXISTS (
   SELECT f.SourceExcelRow,f.YearKey,f.CountryKey,f.StudyLevelKey,f.StudyFieldKey,
          f.LearningModeKey,f.Citizenship,f.Age,f.UsedChatGPT,f.UsageFrequency,
          f.PerformanceScore,f.PerformanceClass,f.MotivationScore,
          f.AILiteracyScore,f.CriticalThinkingScore,f.SurveyLanguage
   EXCEPT
   SELECT c.SourceExcelRow,c.YearKey,c.CountryKey,c.StudyLevelKey,c.StudyFieldKey,
          c.LearningModeKey,c.Citizenship,c.Age,c.UsedChatGPT,c.UsageFrequency,
          c.PerformanceScore,c.PerformanceClass,c.MotivationScore,
          c.AILiteracyScore,c.CriticalThinkingScore,c.SurveyLanguage
  );

  INSERT INTO dwh.FactStudentSurvey(
   SurveyKey,SourceResponseID,SourceExcelRow,YearKey,CountryKey,
   StudyLevelKey,StudyFieldKey,LearningModeKey,Citizenship,Age,
   UsedChatGPT,UsageFrequency,PerformanceScore,PerformanceClass,
   MotivationScore,AILiteracyScore,CriticalThinkingScore,SurveyLanguage
  )
  SELECT
   c.SurveyKey,c.SourceResponseID,c.SourceExcelRow,c.YearKey,c.CountryKey,
   c.StudyLevelKey,c.StudyFieldKey,c.LearningModeKey,c.Citizenship,c.Age,
   c.UsedChatGPT,c.UsageFrequency,c.PerformanceScore,c.PerformanceClass,
   c.MotivationScore,c.AILiteracyScore,c.CriticalThinkingScore,c.SurveyLanguage
  FROM #Clean c
  WHERE NOT EXISTS (
   SELECT 1 FROM dwh.FactStudentSurvey f
   WHERE f.SourceResponseID=c.SourceResponseID
  );
  DECLARE @inserted INT=@@ROWCOUNT;

  INSERT INTO etl.LoadHistory(
   SurveyStaged,SurveyInserted,SurveyUpdated,SurveyLoaded,QualityStatus
  )
  VALUES(
   (SELECT COUNT(*) FROM stg.SurveyImport),@inserted,@updated,
   (SELECT COUNT(*) FROM dwh.FactStudentSurvey),'PENDING'
  );
  COMMIT;
 END TRY
 BEGIN CATCH
  IF @@TRANCOUNT>0 ROLLBACK;
  THROW;
 END CATCH
END;
GO
CREATE OR ALTER PROCEDURE etl.usp_ValidateWarehouse AS
BEGIN
 SET NOCOUNT ON;
 IF EXISTS (
  SELECT 1 FROM stg.SurveyImport s
  WHERE NOT EXISTS (
   SELECT 1 FROM dwh.FactStudentSurvey f
   WHERE f.SourceResponseID=s.SourceResponseID
  )
 ) THROW 51011,'Certaines reponses du staging sont absentes du fait',1;
 IF EXISTS (
  SELECT 1 FROM dwh.FactStudentSurvey
  WHERE UsedChatGPT=0
    AND (PerformanceScore IS NOT NULL OR UsageFrequency IS NOT NULL)
 ) THROW 51013,'Non-utilisateur avec mesures ChatGPT',1;
 IF EXISTS (
  SELECT 1 FROM dwh.FactStudentSurvey
  WHERE PerformanceScore IS NOT NULL AND PerformanceClass IS NULL
 ) THROW 51014,'Classe manquante pour score valide',1;
 IF (
  SELECT COUNT_BIG(*) FROM dwh.FactStudentSurvey
  WHERE YearKey IN (2023,2024) AND UsedChatGPT=1
 ) <> 35703 THROW 51015,'Nombre utilisateurs inattendu : 35703 attendu',1;
 IF (
  SELECT COUNT_BIG(*) FROM dwh.FactStudentSurvey
  WHERE YearKey IN (2023,2024) AND PerformanceScore BETWEEN 1 AND 5
 ) <> 30197 THROW 51016,'Nombre scores valides inattendu : 30197 attendu',1;
 UPDATE etl.LoadHistory SET QualityStatus='OK'
 WHERE LoadID=(SELECT MAX(LoadID) FROM etl.LoadHistory);
 PRINT 'Controle termine : chargement incremental valide.';
END;
GO
CREATE OR ALTER VIEW dwh.vw_Overview AS
SELECT y.AcademicYear,
 COUNT_BIG(*) TotalReponses,
 SUM(CASE WHEN f.UsedChatGPT=1 THEN 1 ELSE 0 END) Utilisateurs,
 SUM(CASE WHEN f.UsedChatGPT=0 THEN 1 ELSE 0 END) NonUtilisateurs,
 SUM(CASE WHEN f.UsedChatGPT IS NULL THEN 1 ELSE 0 END) AdoptionInconnue,
 SUM(CASE WHEN f.PerformanceScore IS NOT NULL THEN 1 ELSE 0 END) ReponsesScoreValides,
 AVG(CONVERT(DECIMAL(10,3),f.PerformanceScore)) MoyennePerformancePercue
FROM dwh.FactStudentSurvey f
JOIN dwh.DimYear y ON y.YearKey=f.YearKey
GROUP BY y.AcademicYear;
GO
"""


def say(msg):
    print(msg, flush=True)


def number_col(ref):
    value = 0
    for char in re.match(r'[A-Z]+', ref).group(0):
        value = value * 26 + ord(char) - 64
    return value - 1


def iter_xlsx(path):
    """Lecture XLSX en streaming : seulement les lignes sont gardees en memoire."""
    with ZipFile(path) as archive:
        shared = []
        if 'xl/sharedStrings.xml' in archive.namelist():
            with archive.open('xl/sharedStrings.xml') as stream:
                for _, node in ET.iterparse(stream, events=('end',)):
                    if node.tag == NS + 'si':
                        shared.append(''.join(node.itertext()))
                        node.clear()
        sheet_name = 'xl/worksheets/sheet1.xml'
        if sheet_name not in archive.namelist():
            raise RuntimeError('Onglet sheet1 non trouve dans ' + str(path))
        headers = None
        with archive.open(sheet_name) as stream:
            for _, node in ET.iterparse(stream, events=('end',)):
                if node.tag != NS + 'row':
                    continue
                values = {}
                for cell in node.findall(NS + 'c'):
                    ref = cell.attrib.get('r', '')
                    if not ref:
                        continue
                    index = number_col(ref)
                    value_node = cell.find(NS + 'v')
                    inline_node = cell.find(NS + 'is')
                    raw = (value_node.text if value_node is not None else
                           ''.join(inline_node.itertext()) if inline_node is not None else None)
                    if raw is None:
                        continue
                    if cell.attrib.get('t') == 's':
                        values[index] = shared[int(raw)]
                    else:
                        values[index] = raw
                if headers is None:
                    headers = [values.get(i, '') for i in range(max(values) + 1)]
                    yield 'headers', headers
                else:
                    yield int(node.attrib.get('r')), {
                        name: (values.get(i, '') or '') for i, name in enumerate(headers)
                    }
                node.clear()


def tidy(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip()


def valid_int(raw, options):
    try:
        text = tidy(raw)
        if not text:
            return ''
        num = int(text)
        return str(num) if num in options else ''
    except (ValueError, OverflowError):
        return ''


def prepare(source_dir, data_dir):
    data_dir.mkdir(parents=True, exist_ok=True)
    mapping = []
    audit = {}
    for filename, year, stem in SOURCES:
        source = source_dir / filename
        if not source.is_file():
            raise FileNotFoundError(
                'Fichier introuvable : ' + str(source) +
                '\nPlace les deux XLSX dans le meme dossier que ce script, ou passe --source-dir.'
            )
        say('Lecture de ' + filename + ' (' + year + ') ...')
        stats, missing, invalid = collections.Counter(), collections.Counter(), collections.Counter()
        main_csv = data_dir / (stem + '_principal.csv')
        with main_csv.open('w', encoding='utf-8', newline='') as fmain:
            main_writer = csv.writer(fmain, lineterminator='\n')
            main_writer.writerow(MAIN_HEADER)
            headers = []
            for line, row in iter_xlsx(source):
                if line == 'headers':
                    headers = row
                    for i, code in enumerate(headers, 1):
                        mapping.append([
                            year, i, code,
                            LABELS.get(code, 'Code source conserve, libelle detaille non documente')
                        ])
                    for essential in ('Q1', 'Q3', 'Q4', 'Q8', 'Q10', 'Q11', 'Q15', 'Q27b'):
                        if essential not in headers:
                            raise ValueError('Colonne obligatoire manquante : ' + essential)
                    continue
                stats['reponses'] += 1
                citizenship = tidy(row.get('Q1'))
                country = tidy(row.get('Q4'))
                age = valid_int(row.get('Q3'), range(18, 101))
                level = valid_int(row.get('Q8'), (1, 2, 3))
                field = valid_int(row.get('Q10'), (1, 2, 3, 4))
                learning = valid_int(row.get('Q11'), (1, 2, 3))
                if year == '2023-2024':
                    value = tidy(row.get('Q13'))
                    used = '1' if value == '1' else '0' if value == '2' else ''
                else:
                    value = tidy(row.get('Q13a'))
                    used = value if value in ('0', '1') else ''
                if used == '1':
                    stats['utilisateurs'] += 1
                elif used == '0':
                    stats['non_utilisateurs'] += 1
                else:
                    stats['adoption_inconnue'] += 1
                freq = valid_int(row.get('Q15'), (1,2,3,4,5)) if used == '1' else ''
                scores = []
                for code in ('Q27b', 'Q26f', 'Q29i', 'Q29e'):
                    value = valid_int(row.get(code), (1,2,3,4,5)) if used == '1' else ''
                    scores.append(value)
                    if value:
                        stats['valides_' + code] += 1
                    else:
                        missing[code] += 1
                    if used == '1' and tidy(row.get(code)) and not value:
                        invalid[code] += 1
                lang = tidy(row.get('source')).upper()
                if lang not in ('EN', 'AR', 'ES', 'TR', 'JP', 'IT', 'HE'):
                    lang = ''
                    invalid['source'] += 1
                if not country:
                    missing['Q4'] += 1
                if not age:
                    missing['Q3'] += 1
                response_id = year.replace('-', '') + '_' + str(line)
                main_writer.writerow([
                    year, line, response_id, citizenship, country, age, level, field, learning,
                    used, freq, *scores, lang
                ])
                if used == '1' and not scores[0]:
                    stats['utilisateurs_sans_cible'] += 1
                if stats['reponses'] % 10000 == 0:
                    say('  ... ' + str(stats['reponses']) + ' reponses preparees')
            stats['colonnes_sources'] = len(headers)
        audit[year] = {
            'stats': dict(stats), 'valeurs_manquantes': dict(missing),
            'anomalies': dict(invalid), 'fichier': filename,
        }
        say('  -> ' + str(stats['reponses']) + ' reponses')
    with (data_dir / 'mapping_colonnes.csv').open('w', newline='', encoding='utf-8-sig') as f:
        writer = csv.writer(f)
        writer.writerow(['Vague', 'OrdreColonne', 'CodeQuestion', 'Description'])
        writer.writerows(mapping)
    (data_dir / 'audit_transformations.json').write_text(
        json.dumps(audit, indent=2, ensure_ascii=False), encoding='utf-8'
    )
    return audit


def verify_csv(data_dir):
    totals = collections.Counter()
    for _, year, stem in SOURCES:
        path = data_dir / (stem + '_principal.csv')
        if not path.is_file():
            raise FileNotFoundError('CSV introuvable: ' + str(path))
        with path.open('r', encoding='utf-8', newline='') as f:
            row_count = sum(1 for _ in csv.reader(f)) - 1
        totals['responses'] += row_count
        say(year + ' principal: ' + str(row_count) + ' lignes')
    if totals['responses'] != EXPECTED_TOTAL:
        raise RuntimeError('Total inattendu. Attendu : 46181 reponses; obtenu : ' + str(dict(totals)))
    return totals


def open_connection(pyodbc, server, db='master'):
    drivers = pyodbc.drivers()
    driver = next((d for d in (
        'ODBC Driver 18 for SQL Server', 'ODBC Driver 17 for SQL Server',
        'SQL Server Native Client 11.0', 'SQL Server'
    ) if d in drivers), None)
    if not driver:
        raise RuntimeError(
            "Pilote ODBC SQL Server non trouve. Installe 'ODBC Driver 18 for SQL Server' de Microsoft.\n" +
            'Pilotes disponibles : ' + repr(drivers)
        )
    conn_str = (
        'DRIVER={' + driver + '};SERVER=' + server + ';DATABASE=' + db +
        ';Trusted_Connection=yes;TrustServerCertificate=yes;Encrypt=yes;Connection Timeout=15;'
    )
    return pyodbc.connect(conn_str, autocommit=True)


def sql_batches(sql):
    return [part.strip() for part in re.split(r'^\s*GO\s*(?:--[^\n]*)?$', sql, flags=re.I|re.M)
            if part.strip()]


def setup_database(pyodbc, server):
    say('Connexion SQL Server : ' + server + ' / authentification Windows')
    with open_connection(pyodbc, server, 'master') as conn:
        cur = conn.cursor()
        batches = sql_batches(SQL_INSTALLATION)
        for index, batch in enumerate(batches, 1):
            try:
                cur.execute(batch)
                # For SQL batches with results or multiple statements, nextset drains them.
                while cur.nextset():
                    pass
            except Exception as error:
                raise RuntimeError(
                    'Erreur SQL pendant la creation des tables (lot ' +
                    str(index) + '/' + str(len(batches)) + ') :\n' + str(error)
                ) from error
    say('Tables, dimensions, procedures et vue creees / mises a jour.')


def load_csv(cur, path, table, columns, batch_size, start):
    placeholders = ', '.join('?' for _ in columns)
    names = ', '.join('[' + col + ']' for col in columns)
    statement = 'INSERT INTO ' + table + ' (' + names + ') VALUES (' + placeholders + ')'
    count = 0
    cur.fast_executemany = True
    with path.open('r', encoding='utf-8', newline='') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != columns:
            raise RuntimeError('Colonnes CSV inattendues dans ' + str(path))
        rows = []
        for entry in reader:
            rows.append(tuple(entry[c] if entry[c] != '' else None for c in columns))
            if len(rows) >= batch_size:
                cur.executemany(statement, rows)
                cur.connection.commit()
                count += len(rows)
                rows.clear()
                if count % 5000 < batch_size:
                    say('  ' + path.name + ': ' + str(count) + ' lignes (' +
                        str(int(time.time() - start)) + ' s)')
        if rows:
            cur.executemany(statement, rows)
            cur.connection.commit()
            count += len(rows)
    say('  TERMINE ' + path.name + ': ' + str(count) + ' lignes')
    return count


def load_sql_server(server, data_dir, batch_size):
    try:
        import pyodbc
    except ImportError as e:
        raise RuntimeError(
            'Le module pyodbc est absent. Ouvre PowerShell et execute :\n'
            '  py -m pip install pyodbc\n'
            'Ensuite relance ce fichier Python.'
        ) from e
    setup_database(pyodbc, server)
    started = time.time()
    total_main = 0
    with open_connection(pyodbc, server, DATABASE) as conn:
        conn.autocommit = False
        cur = conn.cursor()
        say('Nettoyage des tables de staging ...')
        cur.execute('EXEC etl.usp_ResetStaging')
        conn.commit()
        for _, _, stem in SOURCES:
            main_csv = data_dir / (stem + '_principal.csv')
            total_main += load_csv(cur, main_csv, 'stg.SurveyImport', MAIN_HEADER, batch_size, started)
        if total_main != EXPECTED_TOTAL:
            raise RuntimeError('Comptes staging incorrects. Chargement DWH interrompu.')
        say('Transformation / alimentation des dimensions et faits ...')
        cur.execute('EXEC etl.usp_TransformLoad')
        conn.commit()
        say('Controle de qualite ...')
        cur.execute('EXEC etl.usp_ValidateWarehouse')
        conn.commit()
        cur.execute("""SELECT COUNT_BIG(*) total,
                           SUM(CASE WHEN UsedChatGPT=1 THEN 1 ELSE 0 END) utilisateurs,
                           SUM(CASE WHEN PerformanceScore IS NOT NULL THEN 1 ELSE 0 END) scores
                       FROM dwh.FactStudentSurvey""")
        fact = cur.fetchone()
        totals = {'reponses': int(fact[0]), 'utilisateurs': int(fact[1]),
                  'scores_notes_valides': int(fact[2])}
        if (totals['reponses'], totals['utilisateurs'], totals['scores_notes_valides']) != (
            EXPECTED_TOTAL, EXPECTED_USERS, EXPECTED_PERFORMANCE
        ):
            raise RuntimeError('Resultats finaux inattendus : ' + str(totals))
        cur.execute('SELECT AcademicYear, TotalReponses, Utilisateurs, ReponsesScoreValides FROM dwh.vw_Overview ORDER BY AcademicYear')
        totals['par_annee'] = [
            dict(annee=row[0], reponses=int(row[1]), utilisateurs=int(row[2]), scores_valides=int(row[3]))
            for row in cur.fetchall()
        ]
        cur.execute('''SELECT TOP (1) SurveyStaged, SurveyInserted, SurveyUpdated,
                              SurveyLoaded, QualityStatus
                       FROM etl.LoadHistory ORDER BY LoadID DESC''')
        load = cur.fetchone()
        totals['dernier_chargement'] = {
            'staging': int(load[0]), 'insertions': int(load[1]),
            'corrections_historisees': int(load[2]), 'total_entrepot': int(load[3]),
            'qualite': load[4],
        }
    totals['serveur'] = server
    totals['base'] = DATABASE
    totals['duree_secondes'] = round(time.time() - started, 1)
    return totals


def report_txt(data_dir, audit, totals=None):
    lines = [
        'RAPPORT ETL PYTHON - IA GENERATIVE & PERFORMANCE ACADEMIQUE',
        '=' * 62,
        'Date : ' + datetime.datetime.now().isoformat(timespec='seconds'),
        'Sources : enquete_2023_2024.xlsx / enquete_2024_2025.xlsx',
        '', 'TRANSFORMATIONS',
        '1. Lecture des 174 colonnes (2023-24) et 180 colonnes (2024-25).',
        '2. Harmonisation de Q13 (1=oui,2=non) et Q13a (1=oui,0=non).',
        '3. Normalisation des textes et valeurs invalides / manquantes -> NULL.',
        '4. Recodage annee, pays etudes Q4, niveau Q8, domaine Q10 et mode Q11.',
        '5. Age Q3 uniquement de 18 a 100, sinon NULL.',
        '6. Usage general Q15 : echelle 1-5, seulement utilisateurs ChatGPT.',
        '7. Performance Q27b (amelioration des notes DECLAREE) : score 1-5.',
        '8. Classes : Faible=1-2 ; Moyenne=3 ; Elevee=4-5 ; NULL si manquant.',
        '9. Motivation Q26f, AI literacy Q29i, pensee critique Q29e.',
        '10. Chargement incremental des faits : insertion des nouvelles reponses,',
        '    mise a jour des corrections et conservation de l ancienne version',
        '    dans etl.FactSurveyRevision.',
        '11. Identifiant technique = annee + numero de ligne Excel; pas de',
        '    suppression de faux doublons sans identifiant etudiant officiel.',
        '12. Schema en etoile simplifie : dimensions annee/pays/niveau/domaine/mode',
        '    et table FactStudentSurvey. BridgeStudentUsage a ete supprimee.',
        'LIMITES : Q27b est une perception et pas une note administrative.',
        '          Aucun suivi individuel entre vagues sans identifiant etudiant stable.',
        '', 'STATISTIQUES',
    ]
    for year in ('2023-2024', '2024-2025'):
        stats = audit.get(year, {}).get('stats', {})
        lines.append(year + ': ' + str(stats))
    if totals is None:
        lines.extend(['', 'Mode preparation uniquement : SQL Server non execute.'])
    else:
        lines.extend(['', 'VALIDATION SQL SERVER', json.dumps(totals, indent=2, ensure_ascii=False)])
    path = data_dir / 'rapport_execution_et_transformations.txt'
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8-sig')
    say('Rapport enregistre : ' + str(path))


def main():
    parser = argparse.ArgumentParser(description='ETL Python vers SQL Server (sans SSIS)')
    parser.add_argument('--server', default='SARRA', help='Instance SQL Server (defaut : SARRA)')
    parser.add_argument('--source-dir', default=None, help='Dossier des deux fichiers .xlsx')
    parser.add_argument('--prepare-only', action='store_true', help='Preparer sans se connecter a SQL Server')
    parser.add_argument('--skip-prep', action='store_true', help='Utiliser les 4 CSV deja prepares dans data/')
    parser.add_argument('--batch-size', type=int, default=1000, help='Taille des lots SQL (defaut : 1000)')
    args = parser.parse_args()
    base_dir = Path(__file__).resolve().parent
    source_dir = Path(args.source_dir).expanduser().resolve() if args.source_dir else base_dir
    data_dir = base_dir / 'data'
    if not 1 <= args.batch_size <= 5000:
        parser.error('--batch-size doit etre entre 1 et 5000')
    begin = time.time()
    try:
        if args.skip_prep:
            audit_path = data_dir / 'audit_transformations.json'
            audit = json.loads(audit_path.read_text(encoding='utf-8')) if audit_path.is_file() else {}
        else:
            audit = prepare(source_dir, data_dir)
        counts = verify_csv(data_dir)
        if args.prepare_only:
            report_txt(data_dir, audit)
            say('OK - preparation terminee (sans SQL Server), en ' + str(round(time.time()-begin, 1)) + ' s.')
            return 0
        totals = load_sql_server(args.server, data_dir, args.batch_size)
        (data_dir / 'validation_chargement.json').write_text(
            json.dumps(totals, indent=2, ensure_ascii=False), encoding='utf-8'
        )
        report_txt(data_dir, audit, totals)
        say('SUCCES - Entrepot ' + DATABASE + ' charge : ' + str(totals['reponses']) +
            ' reponses, ' + str(totals['scores_notes_valides']) +
            ' scores notes valides. Duree totale : ' + str(round(time.time()-begin, 1)) + ' s.')
        return 0
    except Exception as error:
        say('\nERREUR : ' + str(error))
        (data_dir if data_dir.is_dir() else base_dir).joinpath('erreur_etl.txt').write_text(
            repr(error) + '\n', encoding='utf-8'
        )
        return 1


if __name__ == '__main__':
    sys.exit(main())
