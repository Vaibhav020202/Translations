import os
import json
import re
from pathlib import Path
from typing import Dict, List, Any, Optional, Callable, Tuple
import logging
from dataclasses import dataclass, field
from shutil import copy2

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

@dataclass
class TMDLFile:
    """Represents a TMDL file with its metadata and content"""
    file_path: Path
    table_name: str
    content: str
    parsed_data: Dict[str, Any] = field(default_factory=dict)
    is_modified: bool = False
    original_table_name: str = None

    def __post_init__(self):
        if self.original_table_name is None:
            self.original_table_name = self.table_name

class EnhancedPBIPTableRenamer:
    """Enhanced PBIP Table Renamer with Translation Support"""
    
    def __init__(self, pbip_root_path: str):
        """Enhanced init with multi-language support"""
        self.pbip_root = Path(pbip_root_path)
        self.semantic_model_path = None
        self.definition_path = None
        self.tables_path = None
        self.report_path = None
        
        # Critical files
        self.model_tmdl_path = None
        self.relationships_path = None
        self.report_json_path = None
        self.diagram_layout_path = None
        
        self.tmdl_files: List[TMDLFile] = []
        self.backup_dir = self.pbip_root / "backups"
        
        # Multi-language translation support
        self.all_translation_maps: Dict[str, Dict[str, str]] = {}
        self.translation_folder_path: Optional[str] = None
        self.supported_languages: List[str] = []
        self.source_language: Optional[str] = None
        self.target_language: Optional[str] = None
        self.language_detection_confidence: float = 0.0
        self.backup_created: bool = False
        
        # Hierarchy suffixes for different languages
        self.hierarchy_suffixes = {
            'english': 'Hierarchy',
            'hindi': 'पदानुक्रम',
            'french': 'Hiérarchie',
            'spanish': 'Jerarquía',
            'german': 'Hierarchie'
        }
        
        # Single file translation (legacy support)
        self.translation_mapping: Dict[str, str] = {}
        self.applied_translations: List[Tuple[str, str]] = []
        
        self._discover_structure()
        self._validate_structure()
    
    def load_translation_folder(self, translation_folder_path: str) -> bool:
        """
        Load multiple translation files from a folder (English-based only)
        
        Args:
            translation_folder_path (str): Path to folder containing translation JSON files
            
        Returns:
            bool: True if loaded successfully, False otherwise
        """
        try:
            self._load_all_translation_files(translation_folder_path)
            return True
        except Exception as e:
            logger.error(f"Error loading translation folder: {e}")
            return False

    def _discover_structure(self):
        """Discover the actual PBIP structure"""
        # Find semantic model folder
        semantic_model_folders = list(self.pbip_root.glob("*.SemanticModel"))
        if not semantic_model_folders:
            raise FileNotFoundError(f"No .SemanticModel folder found in {self.pbip_root}")
        
        self.semantic_model_path = semantic_model_folders[0]
        self.definition_path = self.semantic_model_path / "definition"
        self.tables_path = self.definition_path / "tables"
        
        # Find diagramLayout.json
        self.diagram_layout_path = self.semantic_model_path / "diagramLayout.json"
        
        # Find report folder
        report_folders = list(self.pbip_root.glob("*.Report"))
        if report_folders:
            self.report_path = report_folders[0]
            # Find the actual report JSON file
            report_json_files = list(self.report_path.glob("*.json"))
            if report_json_files:
                self.report_json_path = report_json_files[0]
        
        # Set file paths
        self.model_tmdl_path = self.definition_path / "model.tmdl"
        self.relationships_path = self.definition_path / "relationships.tmdl"
        
        logger.info(f"Discovered PBIP structure:")
        logger.info(f"  SemanticModel: {self.semantic_model_path.name}")
        logger.info(f"  Report: {self.report_path.name if self.report_path else 'Not found'}")
        logger.info(f"  Tables: {len(list(self.tables_path.glob('*.tmdl')))} TMDL files")
        logger.info(f"  DiagramLayout: {'Found' if self.diagram_layout_path.exists() else 'Not found'}")
    
    def set_custom_paths(self, report_path: Optional[str] = None):
        """Set custom paths for report files if provided by user"""
        if report_path and Path(report_path).exists():
            self.report_json_path = Path(report_path)
            logger.info(f"Using custom report path: {report_path}")

    def _load_all_translation_files(self, translation_folder_path: str) -> None:
        """Load only English-based translation JSON files and create reverse mappings"""
        try:
            folder_path = Path(translation_folder_path)
            if not folder_path.exists():
                raise FileNotFoundError(f"Translation folder not found: {translation_folder_path}")
            
            json_files = list(folder_path.glob("*.json"))
            if not json_files:
                raise FileNotFoundError(f"No JSON translation files found in: {translation_folder_path}")
            
            self.all_translation_maps = {}
            detected_languages = set(['english'])  # English is always the base language
            
            # Load each translation file - only accept English-based files
            for json_file in json_files:
                try:
                    with open(json_file, 'r', encoding='utf-8') as f:
                        translation_data = json.load(f)
                    
                    # Parse filename to determine languages (e.g., eng_hn.json -> english to hindi)
                    filename = json_file.stem.lower()
                    if '_' in filename:
                        parts = filename.split('_')
                        if len(parts) >= 2:
                            source_lang_code = parts[0]
                            target_lang_code = parts[1]
                            
                            # Map language codes to full names
                            lang_mapping = {
                                'eng': 'english', 'en': 'english',
                                'hn': 'hindi', 'hi': 'hindi',
                                'fr': 'french',
                                'es': 'spanish',
                                'de': 'german'
                            }
                            
                            source_lang = lang_mapping.get(source_lang_code, source_lang_code)
                            target_lang = lang_mapping.get(target_lang_code, target_lang_code)
                            
                            # Only accept English-based translation files
                            if source_lang == 'english':
                                map_key = f"{source_lang}_to_{target_lang}"
                                self.all_translation_maps[map_key] = translation_data
                                detected_languages.add(target_lang)
                                logger.info(f"Loaded translation: {source_lang} -> {target_lang} ({len(translation_data)} entries)")
                            else:
                                logger.info(f"Skipping non-English based file: {json_file.name} ({source_lang} -> {target_lang})")
                    
                except Exception as e:
                    logger.warning(f"Could not load translation file {json_file}: {e}")
                    continue
            
            self.supported_languages = sorted(list(detected_languages))
            self.translation_folder_path = translation_folder_path
            
            # Create reverse mappings (target_language -> english)
            self._create_reverse_translation_maps()
            
            logger.info(f"Loaded {len(self.all_translation_maps)} English-based translation mappings")
            logger.info(f"Supported languages: {', '.join(self.supported_languages)}")
            
        except Exception as e:
            raise ValueError(f"Failed to load translation files: {e}")

    def _create_reverse_translation_maps(self) -> None:
        """Create reverse mappings from target languages back to English"""
        try:
            reverse_maps = {}
            
            # Create reverse mappings for each English-based translation
            for map_key, translation_data in self.all_translation_maps.items():
                # e.g., english_to_hindi -> hindi_to_english
                if map_key.startswith('english_to_'):
                    target_lang = map_key.replace('english_to_', '')
                    reverse_key = f"{target_lang}_to_english"
                    
                    # Create reverse mapping (translated_term -> english_term)
                    reverse_maps[reverse_key] = {v: k for k, v in translation_data.items()}
                    logger.info(f"Created reverse mapping: {target_lang} -> english ({len(reverse_maps[reverse_key])} entries)")
            
            # Add reverse mappings to our collection
            self.all_translation_maps.update(reverse_maps)
            
            logger.info(f"Total translation mappings available: {len(self.all_translation_maps)}")
            
        except Exception as e:
            logger.error(f"Error creating reverse translation maps: {e}")

    def _build_translation_chain(self, source_lang: str, target_lang: str) -> dict:
        """IMPROVED: Build translation mapping with better error handling and validation"""
        try:
            if source_lang == target_lang:
                logger.warning(f"Source and target languages are the same: {source_lang}")
                return {}
            
            logger.info(f"=== BUILDING TRANSLATION CHAIN: {source_lang} -> {target_lang} ===")
            
            # Case 1: Direct English-based mapping (english -> target or target -> english)
            if source_lang == 'english':
                direct_key = f"english_to_{target_lang}"
                if direct_key in self.all_translation_maps:
                    logger.info(f"Using direct mapping: english -> {target_lang}")
                    base_mapping = self.all_translation_maps[direct_key].copy()
                    logger.info(f"Direct mapping loaded: {len(base_mapping)} entries")
                    logger.info(f"Sample entries: {dict(list(base_mapping.items())[:3])}")
                else:
                    logger.error(f"No direct English to {target_lang} mapping found")
                    logger.error(f"Available mappings: {list(self.all_translation_maps.keys())}")
                    return {}
                    
            elif target_lang == 'english':
                reverse_key = f"{source_lang}_to_english"
                if reverse_key in self.all_translation_maps:
                    logger.info(f"Using reverse mapping: {source_lang} -> english")
                    base_mapping = self.all_translation_maps[reverse_key].copy()
                    logger.info(f"Reverse mapping loaded: {len(base_mapping)} entries")
                else:
                    logger.error(f"No {source_lang} to English mapping found")
                    return {}
            
            # Case 2: Non-English to Non-English - chain through English
            else:
                source_to_eng_key = f"{source_lang}_to_english"
                eng_to_target_key = f"english_to_{target_lang}"
                
                if (source_to_eng_key not in self.all_translation_maps or 
                    eng_to_target_key not in self.all_translation_maps):
                    logger.error(f"Missing translation files for {source_lang} -> english -> {target_lang}")
                    logger.error(f"Required files: {source_lang[:2]}_eng.json and eng_{target_lang[:2]}.json")
                    return {}
                
                logger.info(f"Chaining translation: {source_lang} -> english -> {target_lang}")
                
                source_to_eng = self.all_translation_maps[source_to_eng_key]
                eng_to_target = self.all_translation_maps[eng_to_target_key]
                
                # Build chained mapping: source_lang -> english -> target_lang
                base_mapping = {}
                successful_chains = 0
                failed_chains = 0
                
                for source_term, english_term in source_to_eng.items():
                    if english_term in eng_to_target:
                        base_mapping[source_term] = eng_to_target[english_term]
                        successful_chains += 1
                    else:
                        logger.debug(f"No {target_lang} translation found for English term: {english_term}")
                        failed_chains += 1
                
                logger.info(f"Chained {successful_chains} terms through English pivot")
                if failed_chains > 0:
                    logger.warning(f"{failed_chains} terms could not be chained (missing target language translations)")
            
            if not base_mapping:
                logger.error(f"No translation mapping could be built for {source_lang} -> {target_lang}")
                return {}
            
            # IMPROVED: Enhanced mapping with hierarchy-specific translations and better validation
            enhanced_mapping = base_mapping.copy()
            source_suffix = self.hierarchy_suffixes.get(source_lang, 'Hierarchy')
            target_suffix = self.hierarchy_suffixes.get(target_lang, 'Hierarchy')
            
            # Add hierarchy suffix translations
            if source_suffix != target_suffix:
                enhanced_mapping[source_suffix] = target_suffix
                logger.info(f"Added hierarchy suffix mapping: {source_suffix} -> {target_suffix}")
            
            # CRITICAL FIX: Validate and clean the mapping
            validated_mapping = {}
            for key, value in enhanced_mapping.items():
                if key and value and key != value:  # Ensure valid key-value pairs
                    validated_mapping[key] = value
                else:
                    logger.warning(f"Skipped invalid mapping: '{key}' -> '{value}'")
            
            logger.info(f"=== FINAL TRANSLATION MAPPING BUILT ===")
            logger.info(f"Total entries: {len(validated_mapping)} (validated from {len(enhanced_mapping)})")
            logger.info(f"Sample mappings:")
            for i, (key, value) in enumerate(list(validated_mapping.items())[:5]):
                logger.info(f"  {key} -> {value}")
            
            return validated_mapping
            
        except Exception as e:
            logger.error(f"Error building translation chain: {e}")
            return {}

    def set_translation_languages(self, source_lang: str, target_lang: str) -> bool:
        """
        Set source and target languages and build the translation mapping
        
        Args:
            source_lang (str): Source language
            target_lang (str): Target language
            
        Returns:
            bool: True if successful, False otherwise
        """
        try:
            if not self.all_translation_maps:
                logger.error("No translation files loaded. Call load_translation_folder() first.")
                return False
            
            if source_lang not in self.supported_languages:
                logger.error(f"Source language '{source_lang}' not supported. Available: {self.supported_languages}")
                return False
            
            if target_lang not in self.supported_languages:
                logger.error(f"Target language '{target_lang}' not supported. Available: {self.supported_languages}")
                return False
            
            self.source_language = source_lang
            self.target_language = target_lang
            
            # Build translation mapping using chaining if needed
            self.translation_mapping = self._build_translation_chain(source_lang, target_lang)
            
            if self.translation_mapping:
                logger.info(f"Translation mapping set: {source_lang} -> {target_lang} ({len(self.translation_mapping)} entries)")
                return True
            else:
                logger.error(f"Failed to build translation mapping for {source_lang} -> {target_lang}")
                return False
            
        except Exception as e:
            logger.error(f"Error setting translation languages: {e}")
            return False

    def auto_detect_and_set_target_language(self, target_lang: str) -> bool:
        """
        Auto-detect current language and set target language
        
        Args:
            target_lang (str): Target language for translation
            
        Returns:
            bool: True if successful, False otherwise
        """
        try:
            detected_lang = self._detect_current_language()
            self.source_language = detected_lang
            
            logger.info(f"Auto-detected source language: {detected_lang} (confidence: {self.language_detection_confidence:.1f}%)")
            
            return self.set_translation_languages(detected_lang, target_lang)
            
        except Exception as e:
            logger.error(f"Error in auto-detection and language setting: {e}")
            return False

    def _validate_structure(self):
        """Validate that all required files exist"""
        required_paths = [
            (self.definition_path, "definition folder"),
            (self.tables_path, "tables folder"),
            (self.model_tmdl_path, "model.tmdl"),
        ]
        
        for path, name in required_paths:
            if not path.exists():
                raise FileNotFoundError(f"Required {name} not found at: {path}")
        
        logger.info("PBIP structure validation complete")
    
    def load_translation_mapping(self, translation_file_path: str) -> bool:
        """
        Load translation mapping from JSON file
        
        Args:
            translation_file_path (str): Path to the translation JSON file
            
        Returns:
            bool: True if loaded successfully, False otherwise
        """
        try:
            with open(translation_file_path, 'r', encoding='utf-8') as f:
                self.translation_mapping = json.load(f)
            
            logger.info(f"Loaded {len(self.translation_mapping)} translations from {translation_file_path}")
            
            # Log sample translations for verification
            sample_keys = list(self.translation_mapping.keys())[:5]
            for key in sample_keys:
                logger.info(f"Translation: '{key}' -> '{self.translation_mapping[key]}'")
            
            return True
        except Exception as e:
            logger.error(f"Error loading translation mapping: {e}")
            return False

    def _detect_current_language(self) -> str:
        """IMPROVED: Analyze TMDL files to detect the current language of table names with better logic"""
        try:
            tables_folder = self.semantic_model_path / "definition" / "tables"
            tmdl_files = list(tables_folder.glob("*.tmdl"))
            
            if not tmdl_files:
                logger.warning("No TMDL files found for language detection")
                return 'english'  # Default assumption
            
            # Collect table names from TMDL files
            found_tables = set()
            found_columns = set()
            
            for tmdl_file in tmdl_files[:10]:  # Check more files for better detection
                try:
                    with open(tmdl_file, 'r', encoding='utf-8') as f:
                        content = f.read()
                    
                    # Extract table names from content
                    table_name = self._extract_table_name_from_content(content)
                    if table_name:
                        found_tables.add(table_name)
                    
                    # Also extract some column names for better detection
                    lines = content.split('\n')
                    for line in lines[:50]:  # Check first 50 lines
                        line = line.strip()
                        # Extract column names
                        if line.startswith('column '):
                            col_match = re.match(r'column\s+["\']?([^"\'\s{]+)["\']?', line)
                            if col_match:
                                found_columns.add(col_match.group(1))
                        # Extract sourceColumn references
                        elif 'sourceColumn:' in line:
                            col_match = re.search(r'sourceColumn:\s*["\']?([^"\'\s]+)["\']?', line)
                            if col_match:
                                found_columns.add(col_match.group(1))
                    
                except Exception as e:
                    logger.warning(f"Error reading {tmdl_file} for language detection: {e}")
                    continue
            
            if not found_tables and not found_columns:
                logger.warning("No table names or columns found for language detection")
                return 'english'
            
            logger.info(f"Found for analysis: {len(found_tables)} tables, {len(found_columns)} columns")
            logger.info(f"Sample tables: {list(found_tables)[:3]}")
            logger.info(f"Sample columns: {list(found_columns)[:5]}")
            
            # Enhanced language detection with better scoring
            language_scores = {}
            all_terms = found_tables.union(found_columns)
            
            for lang in self.supported_languages:
                score = 0
                exact_matches = 0
                total_checks = 0
                
                # Check direct mappings from this language to English
                lang_to_eng_key = f"{lang}_to_english"
                eng_to_lang_key = f"english_to_{lang}"
                
                # Method 1: Check if terms are in this language (reverse mapping)
                if lang_to_eng_key in self.all_translation_maps:
                    lang_terms = set(self.all_translation_maps[lang_to_eng_key].keys())
                    exact_matches = len(all_terms.intersection(lang_terms))
                    score += exact_matches * 20  # High weight for exact matches
                    total_checks += len(lang_terms)
                
                # Method 2: Check if terms are English terms translated TO this language
                if eng_to_lang_key in self.all_translation_maps:
                    lang_terms = set(self.all_translation_maps[eng_to_lang_key].values())
                    eng_matches = len(all_terms.intersection(lang_terms))
                    score += eng_matches * 20
                    total_checks += len(lang_terms)
                
                # Method 3: Check if terms are English terms that could be translated FROM this language
                if lang == 'english':
                    # For English, check if our terms match English keys in any translation
                    for map_key, translation_data in self.all_translation_maps.items():
                        if map_key.startswith('english_to_'):
                            eng_terms = set(translation_data.keys())
                            eng_exact = len(all_terms.intersection(eng_terms))
                            score += eng_exact * 25  # Higher weight for English matches
                            total_checks += len(eng_terms)
                
                # Method 4: Substring/partial matching (lower weight)
                for term in all_terms:
                    if lang_to_eng_key in self.all_translation_maps:
                        for lang_term in self.all_translation_maps[lang_to_eng_key].keys():
                            if len(term) > 3 and len(lang_term) > 3:
                                if term.lower() in lang_term.lower() or lang_term.lower() in term.lower():
                                    score += 1
                    
                    if eng_to_lang_key in self.all_translation_maps:
                        for lang_term in self.all_translation_maps[eng_to_lang_key].values():
                            if len(term) > 3 and len(lang_term) > 3:
                                if term.lower() in lang_term.lower() or lang_term.lower() in term.lower():
                                    score += 1
                
                # Calculate confidence percentage with better normalization
                if total_checks > 0:
                    # Primary confidence based on exact matches
                    primary_confidence = (exact_matches / max(len(all_terms), 1)) * 100
                    # Secondary confidence based on total score vs checks
                    secondary_confidence = (score / max(total_checks, 1)) * 100
                    # Combined confidence with weight towards exact matches
                    confidence = (primary_confidence * 0.7) + (secondary_confidence * 0.3)
                else:
                    confidence = 0
                
                language_scores[lang] = confidence
                
                logger.info(f"Language '{lang}': {exact_matches} exact matches, total score: {score}, confidence: {confidence:.1f}%")
            
            # Find the language with highest confidence
            if language_scores:
                detected_lang = max(language_scores, key=language_scores.get)
                self.language_detection_confidence = language_scores[detected_lang]
                
                # If confidence is very low (< 5%), default to English
                if self.language_detection_confidence < 5.0:
                    logger.warning(f"Low confidence detection ({self.language_detection_confidence:.1f}%), defaulting to English")
                    detected_lang = 'english'
                    self.language_detection_confidence = language_scores.get('english', 0.0)
                
                logger.info(f"Final detection: {detected_lang} (confidence: {self.language_detection_confidence:.1f}%)")
                return detected_lang
            else:
                logger.warning("Could not detect language, defaulting to English")
                return 'english'
                
        except Exception as e:
            logger.error(f"Error during language detection: {e}")
            return 'english'

    def discover_tables(self) -> List[TMDLFile]:
        """Discover all table TMDL files"""
        self.tmdl_files.clear()
        
        for tmdl_file in self.tables_path.glob("*.tmdl"):
            try:
                with open(tmdl_file, 'r', encoding='utf-8') as f:
                    content = f.read()
                
                # Extract table name from content
                table_name = self._extract_table_name_from_content(content)
                if not table_name:
                    table_name = tmdl_file.stem
                
                tmdl_obj = TMDLFile(
                    file_path=tmdl_file,
                    table_name=table_name,
                    content=content
                )
                
                self.tmdl_files.append(tmdl_obj)
                logger.info(f"Discovered table: '{table_name}' (file: {tmdl_file.name})")
                
            except Exception as e:
                logger.error(f"Error reading {tmdl_file}: {e}")
        
        return self.tmdl_files
    
    def _extract_table_name_from_content(self, content: str) -> Optional[str]:
        """Extract table name from TMDL content"""
        patterns = [
            r'table\s+[\'"]([^\'\"]+)[\'"]',  # quoted names
            r'table\s+([a-zA-Z_][a-zA-Z0-9_]*)',  # unquoted names
            r'table\s+([^\s\{]+)'  # any non-space, non-brace chars
        ]
        
        for pattern in patterns:
            match = re.search(pattern, content, re.IGNORECASE)
            if match:
                return match.group(1)
        
        return None
    
    def _needs_quotes(self, name: str) -> bool:
        """Check if name needs quotes based on Unicode characters or spaces"""
        return bool(re.search(r'[\s\-\u0900-\u097F\u4e00-\u9fff\u0600-\u06FF\u0100-\u017F]', name))
    
    def _format_table_name(self, name: str) -> str:
        """Format table name with quotes if needed"""
        return f"'{name}'" if self._needs_quotes(name) else name
    
    def _needs_dax_quotes(self, name: str) -> bool:
        """Always return True to quote all table names in DAX contexts for consistency"""
        # Quote all table names in DAX to avoid any issues with special characters, spaces, or accents
        return True
    
    def _format_dax_table_name(self, name: str) -> str:
        """Format table name for DAX with single quotes - always quote for consistency"""
        return f"'{name}'"
    
    def translate_table_name(self, table_name: str) -> Optional[str]:
        """
        Get translation for table name if available
        
        Args:
            table_name (str): Original table name
            
        Returns:
            Optional[str]: Translated name if available, None otherwise
        """
        if not self.translation_mapping:
            return None
        
        return self.translation_mapping.get(table_name)
    
    def preview_table_translations(self) -> Dict[str, str]:
        """
        Preview what table translations will be applied
        
        Returns:
            Dict[str, str]: Dictionary of table_name -> translated_name for tables that have translations
        """
        if not self.translation_mapping:
            return {}
        
        preview = {}
        for tmdl_file in self.tmdl_files:
            table_name = tmdl_file.table_name
            if table_name in self.translation_mapping:
                preview[table_name] = self.translation_mapping[table_name]
        
        return preview
    
    def get_translation_summary(self) -> Dict[str, Any]:
        """Get summary of translation mapping and potential matches"""
        if not self.translation_mapping:
            return {"error": "No translation mapping loaded"}
        
        all_tables = [tmdl.table_name for tmdl in self.tmdl_files]
        
        summary = {
            "total_translations_available": len(self.translation_mapping),
            "total_tables_in_model": len(all_tables),
            "matches_found": 0,
            "tables_to_translate": [],
            "unmatched_tables": [],
            "unused_translations": []
        }
        
        for table in all_tables:
            if table in self.translation_mapping:
                summary["matches_found"] += 1
                summary["tables_to_translate"].append(f"{table} -> {self.translation_mapping[table]}")
            else:
                summary["unmatched_tables"].append(table)
        
        used_translations = set(table for table in all_tables if table in self.translation_mapping)
        summary["unused_translations"] = [trans for trans in self.translation_mapping.keys() if trans not in used_translations]
        
        return summary
    
    def update_m_query_references_enhanced(self, old_name: str, new_name: str) -> int:
        """FIXED: Enhanced M Query reference updating - preserves ALL source references"""
        updates_count = 0
        
        for tmdl_file in self.tmdl_files:
            original_content = tmdl_file.content
            
            # CRITICAL FIX: Preserve source references by temporarily replacing them with placeholders
            preserved_sources = []
            content_to_process = tmdl_file.content
            
            # Find and preserve all source references with unique placeholders
            source_patterns = [
                rf'Source\{{[^}}]*Item=\"[^\"]*\"[^}}]*\}}\[Data\]',
                rf'Source\{{[^}}]*Name=\"[^\"]*\"[^}}]*\}}\[Data\]', 
                rf'Source\{{[^}}]*Worksheet=\"[^\"]*\"[^}}]*\}}\[Data\]',
                rf'[A-Za-z0-9_]+_Sheet\s*=\s*Source\{{[^}}]*\}}\[Data\]',
                rf'Excel\.Workbook\([^)]*\)',
                rf'File\.Contents\([^)]*\)'
            ]
            
            placeholder_counter = 0
            for pattern in source_patterns:
                matches = re.finditer(pattern, content_to_process, re.IGNORECASE)
                for match in matches:
                    placeholder = f"__SOURCE_PLACEHOLDER_{placeholder_counter}__"
                    preserved_sources.append((placeholder, match.group(0)))
                    content_to_process = content_to_process.replace(match.group(0), placeholder)
                    placeholder_counter += 1
            
            # Now apply M Query updates on the content with preserved sources
            m_query_update_patterns = [
                # partition TableName = m -> partition NewTableName = m
                (rf'(\bpartition\s+){re.escape(old_name)}(\s*=\s*m)', rf'\g<1>{new_name}\g<2>'),

                # Table references in function calls
                (rf'(\b(?:Table\.NestedJoin|Table\.Join|Table\.Combine|Table\.ExpandTableColumn|Table\.AddColumn|Table\.SelectColumns|Table\.TransformColumns|Table\.Group|Table\.Sort|Table\.Distinct|Table\.Filter|Table\.SelectRows|Table\.RemoveColumns|Table\.RenameColumns|Table\.ReorderColumns|Table\.InsertRows|Table\.RemoveRows|Table\.ReplaceRows|Table\.ReplaceValue|Table\.TransformRows|Table\.AddIndexColumn|Table\.AddKey|Table\.ReplaceMatchingRows|Table\.SplitColumn|Table\.CombineColumns|Table\.Pivot|Table\.Unpivot|Table\.Transpose|Table\.FromRecords|Table\.FromList|Table\.FromValue|Table\.FromPartitions|Table\.FromRows|Table\.FromColumns)\s*\([^,]*,\s*){re.escape(old_name)}(\s*[,\)])', 
                rf'\g<1>{new_name}\g<2>'),

                # Direct table references in M queries  
                (rf'(\s+){re.escape(old_name)}(\s*,)', rf'\g<1>{new_name}\g<2>'),

                # Table references in brackets/parentheses
                (rf'(\{{{{\s*){re.escape(old_name)}(\s*}}}})', rf'\1{new_name}\2'),
                (rf'(\(\s*){re.escape(old_name)}(\s*\))', rf'\g<1>{new_name}\g<2>'),

                # Table references in let/in expressions
                (rf'(\bin\s+.*?){re.escape(old_name)}(\s*[,)])', rf'\g<1>{new_name}\g<2>'),

                # Specific fix for NestedJoin/Join patterns
                (rf'(Table\.(?:NestedJoin|Join)\s*\([^,]+,\s*[^,]+,\s*){re.escape(old_name)}(\s*,)', rf'\g<1>{new_name}\g<2>'),

                # Parameter list patterns
                (rf'(,\s*){re.escape(old_name)}(\s*,)', rf'\g<1>{new_name}\g<2>'),
                (rf'(,\s*){re.escape(old_name)}(\s*\))', rf'\g<1>{new_name}\g<2>'),
                (rf'(\(\s*){re.escape(old_name)}(\s*,)', rf'\g<1>{new_name}\g<2>'),
            ]
            
            # Apply update patterns
            for pattern, replacement in m_query_update_patterns:
                new_content = re.sub(pattern, replacement, content_to_process, 
                                flags=re.IGNORECASE | re.MULTILINE)
                if new_content != content_to_process:
                    logger.info(f"Applied M Query pattern in {tmdl_file.table_name}")
                content_to_process = new_content
            
            # CRITICAL FIX: Restore all preserved source references
            for placeholder, original_source in preserved_sources:
                content_to_process = content_to_process.replace(placeholder, original_source)
            
            # Update the file content
            tmdl_file.content = content_to_process
            
            if tmdl_file.content != original_content:
                tmdl_file.is_modified = True
                updates_count += 1
                logger.info(f"Updated enhanced M Query references in '{tmdl_file.table_name}' while preserving sources")
        
        return updates_count
    
    def create_multi_language_backup(self) -> Optional[Path]:
        """Create backup with multi-language support information"""
        try:
            from datetime import datetime
            import shutil
            
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            source_short = self.source_language[:2] if self.source_language else "src"
            target_short = self.target_language[:2] if self.target_language else "tgt"
            
            backup_folder = self.pbip_root / f"backup_translate_{source_short}_to_{target_short}_{timestamp}"
            backup_folder.mkdir(exist_ok=True)
            
            # Backup semantic model
            if self.semantic_model_path and self.semantic_model_path.exists():
                semantic_backup = backup_folder / "SemanticModel"
                shutil.copytree(self.semantic_model_path, semantic_backup)
                logger.info(f"Backed up semantic model to {semantic_backup}")
            
            # Backup report
            if self.report_path and self.report_path.exists():
                report_backup = backup_folder / "Report"
                shutil.copytree(self.report_path, report_backup)
                logger.info(f"Backed up report to {report_backup}")
            
            # Save translation info
            translation_info = {
                "source_language": self.source_language,
                "target_language": self.target_language,
                "detection_confidence": self.language_detection_confidence,
                "translation_count": len(self.translation_mapping),
                "timestamp": timestamp,
                "supported_languages": self.supported_languages,
                "translation_folder": self.translation_folder_path,
                "available_mappings": list(self.all_translation_maps.keys())
            }
            
            info_file = backup_folder / "translation_info.json"
            with open(info_file, 'w', encoding='utf-8') as f:
                json.dump(translation_info, f, indent=2, ensure_ascii=False)
            
            self.backup_created = True
            logger.info(f"Multi-language backup created: {backup_folder}")
            return backup_folder
            
        except Exception as e:
            logger.error(f"Failed to create multi-language backup: {e}")
            return None

    def get_table_by_name(self, table_name: str) -> Optional[TMDLFile]:
        """Get table by name"""
        for tmdl_file in self.tmdl_files:
            if tmdl_file.table_name == table_name:
                return tmdl_file
        return None
    
    def list_tables(self) -> List[str]:
        """List all discovered tables"""
        return [tmdl.table_name for tmdl in self.tmdl_files]
    
    def update_table_definition(self, old_name: str, new_name: str) -> bool:
        """Update the table definition in its TMDL file with translation support"""
        target_table = self.get_table_by_name(old_name)
        if not target_table:
            logger.error(f"Table '{old_name}' not found")
            return False
        
        original_content = target_table.content
        formatted_new_name = self._format_table_name(new_name)
        
        # Update table definition line with support for quoted names
        patterns = [
            # Handle quoted original names
            (rf'(table\s+[\'"]){re.escape(old_name)}([\'"])', rf'\g<1>{new_name}\g<2>'),
            # Handle unquoted original names
            (rf'(table\s+){re.escape(old_name)}(\s|$)', rf'\g<1>{formatted_new_name}\g<2>'),
        ]
        
        content_updated = False
        for pattern, replacement in patterns:
            new_content = re.sub(pattern, replacement, target_table.content, flags=re.IGNORECASE)
            if new_content != target_table.content:
                target_table.content = new_content
                target_table.table_name = new_name
                target_table.is_modified = True
                content_updated = True
                logger.info(f"Updated table definition: '{old_name}' -> '{new_name}'")
                break
        
        if not content_updated:
            logger.warning(f"Could not update table definition for '{old_name}'")
            return False
        
        return True

    def ensure_all_table_names_quoted_in_dax_enhanced(self, old_name: str, new_name: str) -> int:
        """
        ENHANCED: Post-processing step to ensure ALL translated table names are quoted in DAX contexts
        This function specifically looks for translated table names and ensures they are quoted
        """
        updates_count = 0
        
        logger.info(f"Enhanced post-processing: Ensuring translated table '{new_name}' is quoted in all DAX contexts")
        
        # Check if new_name is in our translation mapping (either as key or value)
        is_translated_name = False
        if self.translation_mapping:
            is_translated_name = (new_name in self.translation_mapping.values() or 
                                new_name in self.translation_mapping.keys())
        
        # Always quote non-ASCII table names or translated names
        needs_quoting = (is_translated_name or 
                        bool(re.search(r'[^\x00-\x7F]', new_name)) or  # Non-ASCII chars
                        ' ' in new_name or '-' in new_name)  # Spaces or hyphens
        
        if not needs_quoting:
            logger.info(f"Table '{new_name}' doesn't need quoting")
            return 0
        
        for tmdl_file in self.tmdl_files:
            original_content = tmdl_file.content
            
            # Split content into sections to identify DAX vs M Query contexts
            lines = tmdl_file.content.split('\n')
            updated_lines = []
            in_m_query = False
            in_dax_context = False
            
            for line in lines:
                # Check context switches
                if re.match(r'\s*partition\s+.*=\s*m\s*$', line, re.IGNORECASE):
                    in_m_query = True
                    in_dax_context = False
                elif in_m_query and re.match(r'\s*annotation\s+', line, re.IGNORECASE):
                    in_m_query = False
                    in_dax_context = False
                elif re.match(r'\s*(measure|column.*=)', line, re.IGNORECASE):
                    in_dax_context = True
                    in_m_query = False
                elif re.match(r'^\s*partition\s+.*=\s*calculated\s*$', line, re.IGNORECASE):
                    in_dax_context = True
                    in_m_query = False
                elif in_dax_context and not re.match(r'\s*(formatString:|lineageTag:|summarizeBy:|sourceColumn:|annotation|displayFolder:|isHidden:|dataCategory:|mode:|source)', line, re.IGNORECASE):
                    if re.search(r'(SELECTCOLUMNS|IF|CALCULATE|FILTER|SUMX|AVERAGEX|MINX|MAXX|COUNTX|VALUE|MAX|SUM|DIVIDE|TOTALYTD|\+|\-|\*|\/|=|\(|\)|,)', line, re.IGNORECASE):
                        in_dax_context = True
                    else:
                        in_dax_context = False
                elif in_dax_context and re.match(r'\s*(formatString:|lineageTag:|summarizeBy:|sourceColumn:|annotation|displayFolder:|isHidden:|dataCategory:|mode:|source)', line, re.IGNORECASE):
                    in_dax_context = False
                
                # Skip M Query sections
                if in_m_query:
                    updated_lines.append(line)
                    continue
                
                # Process DAX contexts
                if in_dax_context:
                    updated_line = line
                    
                    # Define comprehensive patterns for quoting unquoted table names
                    quoting_patterns = [
                        # Pattern 1: Function first parameter - SUMX(TableName, ...)
                        (rf"(\b(?:SUMX|AVERAGEX|MINX|MAXX|COUNTX|COUNTAX|FILTER|SELECTCOLUMNS|ALL|VALUES|DISTINCT)\s*\(\s*)(?<!'){re.escape(new_name)}(?!')(\s*[,\)])", 
                        rf"\1'{new_name}'\2"),
                        
                        # Pattern 2: Table[Column] references - unquoted table before [
                        (rf"(?<!')(?<!\w){re.escape(new_name)}(?!')(?=\s*\[)", 
                        f"'{new_name}'"),
                        
                        # Pattern 3: Standalone table in expressions
                        (rf"(\s|^|,|\()\s*(?<!'){re.escape(new_name)}(?!')(\s*[,\)\[\s])", 
                        rf"\1'{new_name}'\2"),
                        
                        # Pattern 4: After operators
                        (rf"([=+\-*/]\s*)(?<!'){re.escape(new_name)}(?!')(\s*[\[,])", 
                        rf"\1'{new_name}'\2"),
                        
                        # Pattern 5: In nested function calls
                        (rf"(\bCALCULATE\s*\([^,]+,\s*(?:FILTER\s*\(\s*)?)(?<!'){re.escape(new_name)}(?!')(\s*[\[,])", 
                        rf"\1'{new_name}'\2"),
                    ]
                    
                    for pattern, replacement in quoting_patterns:
                        new_line = re.sub(pattern, replacement, updated_line, flags=re.IGNORECASE)
                        if new_line != updated_line:
                            updated_line = new_line
                            logger.debug(f"Applied quoting pattern: {pattern}")
                    
                    updated_lines.append(updated_line)
                else:
                    updated_lines.append(line)
            
            new_content = '\n'.join(updated_lines)
            
            if new_content != tmdl_file.content:
                tmdl_file.content = new_content
                tmdl_file.is_modified = True
                updates_count += 1
                logger.info(f"Enhanced DAX quoting post-processing completed in '{tmdl_file.table_name}'")
        
        return updates_count

    def update_dax_references_comprehensive(self, old_name: str, new_name: str) -> int:
        """FIXED: Enhanced DAX updating with better multiline pattern matching"""
        updates_count = 0

        # Check if this is a translated name that needs quoting
        is_translated = (self.translation_mapping and 
                        (new_name in self.translation_mapping.values() or 
                        old_name in self.translation_mapping))
        
        # Always quote translated names or names with special characters
        needs_quoting = (is_translated or 
                        bool(re.search(r'[^\x00-\x7F]', new_name)) or  # Non-ASCII
                        ' ' in new_name or '-' in new_name)
        
        if needs_quoting:
            dax_formatted_new = f"'{new_name}'"
        else:
            dax_formatted_new = new_name
            
        # Handle old name variants
        old_variants = [old_name]
        if self._needs_dax_quotes(old_name):
            old_variants.append(f"'{old_name}'")

        logger.info(f"DAX Update: '{old_name}' -> {dax_formatted_new}")

        for tmdl_file in self.tmdl_files:
            original = tmdl_file.content
            content = tmdl_file.content
            
            for variant in old_variants:
                escaped_variant = re.escape(variant)
                
                # ENHANCED patterns with better multiline support
                dax_patterns = [
                    # Pattern 1: Iterator functions with multiline support
                    (rf"(\b(?:SUMX|AVERAGEX|MINX|MAXX|COUNTX|COUNTAX|RANKX|CONCATENATEX|PRODUCTX)\s*\(\s*(?:\r?\n\s*)?){escaped_variant}(\s*(?:\r?\n\s*)?(?:,|\)))", 
                    rf"\1{dax_formatted_new}\2"),
                    
                    # Pattern 2: Table functions with multiline support  
                    (rf"(\b(?:FILTER|SELECTCOLUMNS|ADDCOLUMNS|SUMMARIZE|ALL|ALLNOBLANKROW|ALLSELECTED|VALUES|DISTINCT|CALCULATETABLE)\s*\(\s*(?:\r?\n\s*)?){escaped_variant}(\s*(?:\r?\n\s*)?(?:,|\)))", 
                    rf"\1{dax_formatted_new}\2"),
                    
                    # Pattern 3: Table[Column] references
                    (rf"{escaped_variant}(\s*\[)", rf"{dax_formatted_new}\1"),
                    
                    # Pattern 4: CALCULATE functions with filters
                    (rf"(\b(?:CALCULATE|CALCULATETABLE)\s*\([^,]+,\s*(?:\r?\n\s*)?(?:FILTER\s*\(\s*(?:\r?\n\s*)?)?){escaped_variant}(\s*[\[,\)])", 
                    rf"\1{dax_formatted_new}\2"),
                    
                    # Pattern 5: After commas and parentheses (standalone table references)
                    (rf"(,\s*(?:\r?\n\s*)?){escaped_variant}(\s*(?:\r?\n\s*)?[,\)\[])", 
                    rf"\1{dax_formatted_new}\2"),
                    
                    # Pattern 6: After opening parenthesis (first parameter)
                    (rf"(\(\s*(?:\r?\n\s*)?){escaped_variant}(\s*(?:\r?\n\s*)?[,\)])", 
                    rf"\1{dax_formatted_new}\2"),
                ]
                
                for pattern, replacement in dax_patterns:
                    new_content = re.sub(pattern, replacement, content, flags=re.IGNORECASE | re.MULTILINE | re.DOTALL)
                    if new_content != content:
                        content = new_content
                        logger.debug(f"Applied DAX pattern for '{variant}' -> '{dax_formatted_new}'")

            if content != original:
                tmdl_file.content = content
                tmdl_file.is_modified = True
                updates_count += 1
                logger.info(f"Updated DAX references in '{tmdl_file.table_name}'")

        return updates_count

    def fix_function_first_parameters(self) -> int:
        """Specialized fix for unquoted table names in function first parameters"""
        if not self.translation_mapping:
            return 0
            
        updates_count = 0
        translated_names = set(self.translation_mapping.values())
        
        logger.info("Fixing unquoted translated table names in function first parameters...")
        
        for translated_name in translated_names:
            quoted_name = f"'{translated_name}'"
            
            for tmdl_file in self.tmdl_files:
                original_content = tmdl_file.content
                
                # Specific patterns for function first parameters
                function_patterns = [
                    # SUMX(\n    TableName, -> SUMX(\n    'TableName',
                    (rf"(\bSUMX\s*\(\s*(?:\r?\n\s*)?){re.escape(translated_name)}(\s*(?:\r?\n\s*)?,)", 
                    rf"\1{quoted_name}\2"),
                    
                    # AVERAGEX(\n    TableName, -> AVERAGEX(\n    'TableName',
                    (rf"(\bAVERAGEX\s*\(\s*(?:\r?\n\s*)?){re.escape(translated_name)}(\s*(?:\r?\n\s*)?,)", 
                    rf"\1{quoted_name}\2"),
                    
                    # SELECTCOLUMNS(\n    TableName, -> SELECTCOLUMNS(\n    'TableName',
                    (rf"(\bSELECTCOLUMNS\s*\(\s*(?:\r?\n\s*)?){re.escape(translated_name)}(\s*(?:\r?\n\s*)?,)", 
                    rf"\1{quoted_name}\2"),
                    
                    # FILTER(\n    TableName, -> FILTER(\n    'TableName',
                    (rf"(\bFILTER\s*\(\s*(?:\r?\n\s*)?){re.escape(translated_name)}(\s*(?:\r?\n\s*)?,)", 
                    rf"\1{quoted_name}\2"),
                ]
                
                content = tmdl_file.content
                for pattern, replacement in function_patterns:
                    new_content = re.sub(pattern, replacement, content, flags=re.IGNORECASE | re.MULTILINE)
                    if new_content != content:
                        content = new_content
                        logger.info(f"Fixed function parameter: {translated_name} -> {quoted_name}")
                
                if content != original_content:
                    tmdl_file.content = content
                    tmdl_file.is_modified = True
                    updates_count += 1
        
        return updates_count

    def fix_translated_table_quoting_comprehensive(self) -> int:
        """NEW: Comprehensive fix for translated table names in ALL DAX contexts"""
        if not self.translation_mapping:
            return 0
        
        updates_count = 0
        
        # Get all translated names (values in the mapping)
        translated_names = set(self.translation_mapping.values())
        
        logger.info(f"Fixing quoting for {len(translated_names)} translated table names")
        
        for translated_name in translated_names:
            logger.info(f"Processing translated table: {translated_name}")
            
            # Always quote translated names
            quoted_name = f"'{translated_name}'"
            
            for tmdl_file in self.tmdl_files:
                original_content = tmdl_file.content
                content = tmdl_file.content
                
                # Split into lines to identify DAX contexts
                lines = content.split('\n')
                updated_lines = []
                in_dax_context = False
                
                for line_num, line in enumerate(lines):
                    # Detect DAX contexts
                    if re.match(r'\s*(?:measure|column\s+.*=|partition\s+.*=\s*calculated)', line, re.IGNORECASE):
                        in_dax_context = True
                    elif re.match(r'\s*partition\s+.*=\s*m', line, re.IGNORECASE):
                        in_dax_context = False
                    elif re.match(r'\s*(?:formatString|lineageTag|annotation|displayFolder|isHidden|dataCategory|mode|source):', line, re.IGNORECASE):
                        in_dax_context = False
                    
                    if in_dax_context:
                        updated_line = line
                        
                        # Comprehensive patterns for unquoted translated table names
                        quoting_patterns = [
                            # Function first parameter: SUMX(TableName, -> SUMX('TableName',
                            (rf"(\b(?:SUMX|AVERAGEX|MINX|MAXX|COUNTX|COUNTAX|RANKX|CONCATENATEX|PRODUCTX)\s*\(\s*){re.escape(translated_name)}(\s*,)", 
                            rf"\1{quoted_name}\2"),
                            
                            # Table functions: FILTER(TableName, -> FILTER('TableName',
                            (rf"(\b(?:FILTER|SELECTCOLUMNS|ADDCOLUMNS|SUMMARIZE|ALL|ALLNOBLANKROW|ALLSELECTED|VALUES|DISTINCT|CALCULATETABLE)\s*\(\s*){re.escape(translated_name)}(\s*,)", 
                            rf"\1{quoted_name}\2"),
                            
                            # Table[Column] references: TableName[Column] -> 'TableName'[Column]
                            (rf"(?<!')(?<!\w){re.escape(translated_name)}(?!')(\s*\[)", 
                            rf"{quoted_name}\1"),
                            
                            # In CALCULATE filters: CALCULATE(..., FILTER(TableName, -> CALCULATE(..., FILTER('TableName',
                            (rf"(\bCALCULATE\s*\([^,]+,\s*(?:FILTER\s*\(\s*)?){re.escape(translated_name)}(\s*[\[,])", 
                            rf"\1{quoted_name}\2"),
                            
                            # After operators: = TableName -> = 'TableName'
                            (rf"([=+\-*/]\s*){re.escape(translated_name)}(\s*[\[,\)])", 
                            rf"\1{quoted_name}\2"),
                            
                            # In IF conditions: IF(condition, TableName[Col] -> IF(condition, 'TableName'[Col]
                            (rf"(\bIF\s*\([^,]*,\s*){re.escape(translated_name)}(\s*\[)", 
                            rf"\1{quoted_name}\2"),
                            
                            # VALUE function: VALUE(TableName[Col] -> VALUE('TableName'[Col]
                            (rf"(\bVALUE\s*\(\s*){re.escape(translated_name)}(\s*\[)", 
                            rf"\1{quoted_name}\2"),
                            
                            # MAX/MIN functions: MAX(TableName[Col] -> MAX('TableName'[Col]
                            (rf"(\b(?:MAX|MIN)\s*\(\s*){re.escape(translated_name)}(\s*\[)", 
                            rf"\1{quoted_name}\2"),
                        ]
                        
                        for pattern, replacement in quoting_patterns:
                            new_line = re.sub(pattern, replacement, updated_line, flags=re.IGNORECASE)
                            if new_line != updated_line:
                                updated_line = new_line
                                logger.debug(f"Line {line_num + 1}: Applied quoting pattern for '{translated_name}'")
                        
                        updated_lines.append(updated_line)
                    else:
                        updated_lines.append(line)
                
                new_content = '\n'.join(updated_lines)
                
                if new_content != original_content:
                    tmdl_file.content = new_content
                    tmdl_file.is_modified = True
                    updates_count += 1
                    logger.info(f"Fixed translated table quoting in '{tmdl_file.table_name}' for '{translated_name}'")
        
        return updates_count

    def fix_unquoted_function_parameters(self, table_name: str) -> int:
        """
        Specific fix for unquoted table names in function parameters
        This runs after the main DAX update to catch any missed instances
        """
        updates_count = 0
        
        # Only process if table name needs quoting
        if not self._needs_dax_quotes(table_name):
            return 0
        
        quoted_name = f"'{table_name}'"
        
        logger.info(f"Fixing unquoted function parameters for: {table_name} -> {quoted_name}")
        
        for tmdl_file in self.tmdl_files:
            original_content = tmdl_file.content
            content = tmdl_file.content
            
            # Split into lines to process DAX contexts only
            lines = content.split('\n')
            updated_lines = []
            in_dax_context = False
            
            for line in lines:
                # Detect DAX context (measures, calculated columns, calculated tables)
                if re.match(r'\s*measure\s+', line, re.IGNORECASE):
                    in_dax_context = True
                elif re.match(r'\s*column\s+.*=', line, re.IGNORECASE):
                    in_dax_context = True
                elif re.match(r'\s*partition\s+.*=\s*calculated', line, re.IGNORECASE):
                    in_dax_context = True
                elif re.match(r'\s*(formatString:|lineageTag:|annotation|displayFolder:|isHidden:)', line, re.IGNORECASE):
                    in_dax_context = False
                elif re.match(r'\s*partition\s+.*=\s*m', line, re.IGNORECASE):
                    in_dax_context = False
                
                if in_dax_context:
                    updated_line = line
                    
                    # Aggressive patterns to catch unquoted table names in function parameters
                    patterns_to_fix = [
                        # Pattern 1: SUMX(\n    TableName, -> SUMX(\n    'TableName',
                        (rf"(\b(?:SUMX|AVERAGEX|MINX|MAXX|COUNTX|COUNTAX)\s*\(\s*(?:\r?\n\s*)?){re.escape(table_name)}(\s*,)", 
                        rf"\1{quoted_name}\2"),
                        
                        # Pattern 2: FILTER(TableName, -> FILTER('TableName',
                        (rf"(\bFILTER\s*\(\s*){re.escape(table_name)}(\s*,)", 
                        rf"\1{quoted_name}\2"),
                        
                        # Pattern 3: SELECTCOLUMNS(TableName, -> SELECTCOLUMNS('TableName',
                        (rf"(\bSELECTCOLUMNS\s*\(\s*){re.escape(table_name)}(\s*,)", 
                        rf"\1{quoted_name}\2"),
                        
                        # Pattern 4: ANY function with TableName as first param
                        (rf"(\b(?:ALL|VALUES|DISTINCT|CALCULATETABLE)\s*\(\s*){re.escape(table_name)}(\s*[,\)])", 
                        rf"\1{quoted_name}\2"),
                        
                        # Pattern 5: YEAR('TableName'[Column]) cases
                        (rf"(\bYEAR\s*\(\s*){re.escape(table_name)}(\s*\[)", 
                        rf"\1{quoted_name}\2"),
                        
                        # Pattern 6: TOTALYTD functions
                        (rf"(\b(?:TOTALYTD|TOTALQTD|TOTALMTD)\s*\([^,]+,\s*){re.escape(table_name)}(\s*\[)", 
                        rf"\1{quoted_name}\2"),
                    ]
                    
                    for pattern, replacement in patterns_to_fix:
                        new_line = re.sub(pattern, replacement, updated_line, flags=re.IGNORECASE)
                        if new_line != updated_line:
                            updated_line = new_line
                            logger.debug(f"Fixed unquoted parameter: {pattern}")
                    
                    updated_lines.append(updated_line)
                else:
                    updated_lines.append(line)
            
            new_content = '\n'.join(updated_lines)
            
            if new_content != original_content:
                tmdl_file.content = new_content
                tmdl_file.is_modified = True
                updates_count += 1
                logger.info(f"Fixed unquoted function parameters in '{tmdl_file.table_name}'")
        
        return updates_count

    def comprehensive_rename_table(self, old_name: str, new_name: str, 
                             create_backup: bool = True) -> Dict[str, Any]:
        """
        IMPROVED: Complete table rename with better source preservation and validation
        """
        logger.info(f"=== COMPREHENSIVE RENAME: '{old_name}' -> '{new_name}' ===")
        
        # Verify table exists
        target_table = self.get_table_by_name(old_name)
        if not target_table:
            raise ValueError(f"Table '{old_name}' not found. Available: {self.list_tables()}")
        
        # Create backup
        backup_path = None
        if create_backup:
            backup_path = self.create_backup()
        
        # Track if this is a translation
        is_translation = old_name in self.translation_mapping and self.translation_mapping[old_name] == new_name
        
        results = {
            'old_name': old_name,
            'new_name': new_name,
            'is_translation': is_translation,
            'backup_path': backup_path,
            'updates': {},
            'success': False,
            'error': None
        }
        
        try:
            # Step 1: Update table definition
            logger.info("Step 1: Updating table definition...")
            results['updates']['table_definition'] = self.update_table_definition(old_name, new_name)
            
            # Step 2: IMPROVED M Query references (with source preservation)
            logger.info("Step 2: Updating M Query references with source preservation...")
            m_query_updates = self.update_m_query_references_enhanced(old_name, new_name)
            results['updates']['m_query_references'] = m_query_updates > 0
            
            # Step 3: Enhanced comprehensive DAX reference updates
            logger.info("Step 3: Updating comprehensive DAX references...")
            dax_updates = self.update_dax_references_comprehensive(old_name, new_name)
            results['updates']['dax_references'] = dax_updates > 0

            # Step 3.5: Fix unquoted function parameters
            logger.info("Step 3.5: Fixing unquoted function parameters...")
            param_updates = self.fix_unquoted_function_parameters(new_name)
            results['updates']['unquoted_params_fix'] = param_updates > 0
            
            # Step 4: Fix internal table DAX references
            logger.info("Step 4: Fixing internal table DAX references...")
            results['updates']['internal_references_fix'] = self.fix_internal_table_references(old_name, new_name)
            
            # Step 4.5: Comprehensive fix for translated table quoting
            logger.info("Step 4.5: Comprehensive translated table names quoting...")
            comprehensive_quote_updates = self.fix_translated_table_quoting_comprehensive()
            results['updates']['comprehensive_translated_quoting'] = comprehensive_quote_updates > 0

            # Step 4.6: Function first parameters fix
            logger.info("Step 4.6: Fixing function first parameters...")
            function_param_updates = self.fix_function_first_parameters()
            results['updates']['function_parameters_fix'] = function_param_updates > 0

            # Step 5: Save TMDL files
            logger.info("Step 5: Saving TMDL files...")
            saved_files = self.save_all_modified_files()
            
            # Step 6: Update relationships.tmdl
            logger.info("Step 6: Updating relationships.tmdl...")
            results['updates']['relationships_tmdl'] = self.update_relationships_tmdl(old_name, new_name)
            
            # Step 7: Update model.tmdl
            logger.info("Step 7: Updating model.tmdl...")
            results['updates']['model_tmdl'] = self.update_model_tmdl(old_name, new_name)
            
            # Step 8: Update auto-generated date tables
            logger.info("Step 8: Updating auto-generated date tables...")
            auto_date_updates = self.update_auto_date_tables(old_name, new_name)
            results['updates']['auto_date_tables'] = auto_date_updates > 0
            
            # Step 9: Fix report.json visual references
            logger.info("Step 9: Fixing report.json visual references...")
            results['updates']['report_json_fix'] = self.fix_report_json_visuals(old_name, new_name)
            
            # Step 10: Fix diagramLayout.json
            logger.info("Step 10: Fixing diagramLayout.json...")
            results['updates']['diagram_layout_fix'] = self.fix_diagram_layout(old_name, new_name)
            
            # Step 11: Rename TMDL file (AFTER all content fixes)
            logger.info("Step 11: Renaming TMDL file...")
            results['updates']['file_rename'] = self.rename_tmdl_file(old_name, new_name)
            
            # Record translation if applicable
            if is_translation:
                self.applied_translations.append((old_name, new_name))
            
            results['success'] = True
            logger.info("=== COMPREHENSIVE RENAME COMPLETE ===")
            
            # Show summary
            logger.info("Updates applied:")
            for component, updated in results['updates'].items():
                status = "✓" if updated else "○"
                logger.info(f"  {status} {component}")
            
        except Exception as e:
            results['error'] = str(e)
            logger.error(f"Error during comprehensive rename: {e}")
        
        return results

    def fix_internal_table_references(self, old_name: str, new_name: str) -> bool:
        """Fix internal DAX references within the table file itself with proper quoting"""
        target_table = self.get_table_by_name(new_name)  # table_name already updated
        if not target_table:
            target_table = self.get_table_by_name(old_name)
            if not target_table:
                logger.error(f"Cannot find table '{old_name}' or '{new_name}' for internal reference fix")
                return False
        
        original_content = target_table.content
        
        # Format for DAX
        dax_formatted_old = self._format_dax_table_name(old_name)
        dax_formatted_new = self._format_dax_table_name(new_name)
        
        # Universal patterns for internal references with DAX quoting
        internal_patterns = []
        
        # Handle quoted old names
        if old_name != dax_formatted_old:  # old name was quoted
            internal_patterns.extend([
                (rf'\b{re.escape(dax_formatted_old)}\b(?=\s*[,\)])', dax_formatted_new),
                (rf'\b{re.escape(dax_formatted_old)}\s*,', f'{dax_formatted_new},'),
                (rf'\b{re.escape(dax_formatted_old)}\s*\)', f'{dax_formatted_new})'),
                (rf'\b{re.escape(dax_formatted_old)}\[', f'{dax_formatted_new}['),
            ])
        else:  # old name was unquoted
            internal_patterns.extend([
                (rf'\b{re.escape(old_name)}\b(?=\s*[,\)])', dax_formatted_new),
                (rf'\b{re.escape(old_name)}\s*,', f'{dax_formatted_new},'),
                (rf'\b{re.escape(old_name)}\s*\)', f'{dax_formatted_new})'),
                (rf'\b{re.escape(old_name)}\[', f'{dax_formatted_new}['),
            ])
        
        # Function-specific patterns
        function_list = '|'.join([
            'SUMX', 'AVERAGEX', 'MINX', 'MAXX', 'COUNTX', 'COUNTAX',
            'FILTER', 'ALL', 'VALUES', 'DISTINCT'
        ])
        
        if old_name != dax_formatted_old:
            internal_patterns.append((
                rf'(\b(?:{function_list})\s*\(\s*){re.escape(dax_formatted_old)}(\s*[,\)])',
                rf'\g<1>{dax_formatted_new}\g<2>'
            ))
        else:
            internal_patterns.append((
                rf'(\b(?:{function_list})\s*\(\s*){re.escape(old_name)}(\s*[,\)])',
                rf'\g<1>{dax_formatted_new}\g<2>'
            ))
        
        for pattern, replacement in internal_patterns:
            target_table.content = re.sub(pattern, replacement, target_table.content, flags=re.IGNORECASE)
        
        changes_made = target_table.content != original_content
        
        if changes_made:
            target_table.is_modified = True
            logger.info(f"Fixed internal table references in {target_table.file_path.name}")
        
        return changes_made
      
    def update_model_tmdl(self, old_name: str, new_name: str) -> bool:
        if not self.model_tmdl_path.exists():
            logger.warning("model.tmdl not found")
            return False

        try:
            with open(self.model_tmdl_path, 'r', encoding='utf-8') as f:
                content = f.read()

            changes_made = False
            formatted_new_name = f"'{new_name}'" if self._needs_quotes(new_name) else new_name

            # --- 1. Update ref table declarations ---
            ref_table_patterns = [
                (rf'(ref\s+table\s+[\'"]){re.escape(old_name)}([\'"])', rf"\1{formatted_new_name}\2"),
                (rf'(ref\s+table\s+){re.escape(old_name)}(\s|$)', rf"\1{formatted_new_name}\2"),
            ]
            for pattern, replacement in ref_table_patterns:
                new_content = re.sub(pattern, replacement, content, flags=re.IGNORECASE)
                if new_content != content:
                    content = new_content
                    changes_made = True
                    logger.info(f"Updated ref table in model.tmdl: '{old_name}' -> '{formatted_new_name}'")
                    break

            # --- 2. ✅ Update partition declarations ---
            partition_pattern = rf'(partition\s+){re.escape(old_name)}(\s*=\s*)m'
            new_content = re.sub(
                partition_pattern,
                rf"\1{formatted_new_name}\2m",   # keep m unquoted
                content,
                flags=re.IGNORECASE
            )
            if new_content != content:
                content = new_content
                changes_made = True
                logger.info(f"Updated partition in model.tmdl: '{old_name}' -> '{formatted_new_name}'")

            # --- 3. Update PBI_QueryOrder annotation ---
            pbi_query_order_pattern = r'(annotation\s+PBI_QueryOrder\s*=\s*\[)([^\]]+)(\])'
            match = re.search(pbi_query_order_pattern, content, re.IGNORECASE | re.DOTALL)
            if match:
                prefix, query_list, suffix = match.groups()
                updated_query_list = re.sub(
                    rf'"{re.escape(old_name)}"',
                    f'"{new_name}"',
                    query_list
                )
                if updated_query_list != query_list:
                    content = content.replace(match.group(0), f"{prefix}{updated_query_list}{suffix}")
                    changes_made = True
                    logger.info(f"Updated PBI_QueryOrder in model.tmdl: '{old_name}' -> '{new_name}'")

            # --- Write changes ---
            if changes_made:
                with open(self.model_tmdl_path, 'w', encoding='utf-8') as f:
                    f.write(content)
                logger.info("Model.tmdl updated successfully")
                return True
            else:
                logger.info("No updates needed in model.tmdl")
                return False

        except Exception as e:
            logger.error(f"Error updating model.tmdl: {e}")
            return False
    
    def update_relationships_tmdl(self, old_name: str, new_name: str) -> bool:
        """FIXED: Update relationships.tmdl without double-quoting table names"""
        if not self.relationships_path.exists():
            logger.warning("relationships.tmdl not found")
            return False
        
        try:
            with open(self.relationships_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            original_content = content
            changes_made = False

            # FIXED: Handle both quoted and unquoted old names properly
            old_name_variants = [old_name]
            if self._needs_quotes(old_name):
                old_name_variants.append(f"'{old_name}'")
            else:
                # Also check if it might be quoted in the file
                old_name_variants.append(f"'{old_name}'")

            # FIXED: Only quote new name if it needs it, don't double-quote
            if self._needs_quotes(new_name):
                formatted_new_name = f"'{new_name}'"
            else:
                formatted_new_name = new_name
            
            # FIXED: More precise patterns that handle existing quotes correctly
            for old_variant in old_name_variants:
                escaped_old = re.escape(old_variant)
                
                # Pattern 1: fromColumn: TableName.Column or fromColumn: 'TableName'.Column
                pattern1 = rf'(\bfromColumn\s*:\s*){escaped_old}(\.\w+)'
                new_content = re.sub(pattern1, rf'\g<1>{formatted_new_name}\g<2>', content, flags=re.IGNORECASE)
                if new_content != content:
                    content = new_content
                    changes_made = True
                    logger.info(f"Updated fromColumn: {old_variant}.xxx -> {formatted_new_name}.xxx")

                # Pattern 2: toColumn: TableName.Column or toColumn: 'TableName'.Column  
                pattern2 = rf'(\btoColumn\s*:\s*){escaped_old}(\.\w+)'
                new_content = re.sub(pattern2, rf'\g<1>{formatted_new_name}\g<2>', content, flags=re.IGNORECASE)
                if new_content != content:
                    content = new_content
                    changes_made = True
                    logger.info(f"Updated toColumn: {old_variant}.xxx -> {formatted_new_name}.xxx")
            
            if changes_made:
                with open(self.relationships_path, 'w', encoding='utf-8') as f:
                    f.write(content)
                logger.info(f"Updated relationships.tmdl: '{old_name}' -> '{formatted_new_name}'")
                return True
            else:
                logger.info("No relationship updates needed")
                return False
                
        except Exception as e:
            logger.error(f"Error updating relationships.tmdl: {e}")
            return False

    def fix_report_json_visuals(self, old_name: str, new_name: str) -> bool:
        """Update report.json visual references with translation support"""
        if not self.report_json_path or not self.report_json_path.exists():
            logger.warning("report.json not found")
            return False
        
        try:
            with open(self.report_json_path, 'r', encoding='utf-8') as f:
                content = f.read()

            original_content = content
            changes_made = False
            
            try:
                report_data = json.loads(content)
            except json.JSONDecodeError as e:
                logger.error(f"Failed to parse report.json: {e}")
                return False
            
            def update_table_references(obj, old_name, new_name):
                nonlocal changes_made
                if isinstance(obj, dict):
                    for key, value in obj.items():
                        if key == "Entity" and value == old_name:
                            obj[key] = new_name
                            changes_made = True
                            logger.info(f"Updated Entity reference: {old_name} -> {new_name}")
                        elif key == "Source" and value == old_name:
                            obj[key] = new_name
                            changes_made = True
                            logger.info(f"Updated Source reference: {old_name} -> {new_name}")
                        elif isinstance(value, (dict, list)):
                            update_table_references(value, old_name, new_name)
                elif isinstance(obj, list):
                    for item in obj:
                        update_table_references(item, old_name, new_name)
            
            # Process sections
            if "sections" in report_data:
                for section in report_data["sections"]:
                    if "visualContainers" in section:
                        for container in section["visualContainers"]:
                            # Process config field
                            if "config" in container and container["config"]:
                                try:
                                    config_data = json.loads(container["config"])
                                    update_table_references(config_data, old_name, new_name)
                                    container["config"] = json.dumps(config_data, separators=(',', ':'))
                                except json.JSONDecodeError:
                                    # Fallback to string replacement
                                    original_config = container["config"]
                                    container["config"] = container["config"].replace(f'"Entity":"{old_name}"', f'"Entity":"{new_name}"')
                                    container["config"] = container["config"].replace(f'"Source":"{old_name}"', f'"Source":"{new_name}"')
                                    if container["config"] != original_config:
                                        changes_made = True
                            
                            # Process filters field
                            if "filters" in container and container["filters"]:
                                try:
                                    filters_data = json.loads(container["filters"])
                                    update_table_references(filters_data, old_name, new_name)
                                    container["filters"] = json.dumps(filters_data, separators=(',', ':'))
                                except json.JSONDecodeError:
                                    original_filters = container["filters"]
                                    container["filters"] = container["filters"].replace(f'"Entity":"{old_name}"', f'"Entity":"{new_name}"')
                                    if container["filters"] != original_filters:
                                        changes_made = True
            
            if changes_made:
                content = json.dumps(report_data, separators=(',', ':'))
            
            # Additional pattern-based replacements
            updated_content = re.sub(rf'\b{re.escape(old_name)}\.', f'{new_name}.', content)
            if updated_content != content:
                content = updated_content
                changes_made = True
            
            if changes_made:
                with open(self.report_json_path, 'w', encoding='utf-8') as f:
                    f.write(content)
                logger.info(f"Report.json visuals updated: '{old_name}' -> '{new_name}'")
                return True
            else:
                logger.info("No report.json updates needed")
                return False
                
        except Exception as e:
            logger.error(f"Error updating report.json: {e}")
            return False
    
    def fix_diagram_layout(self, old_name: str, new_name: str) -> bool:
        """Update diagramLayout.json nodeIndex references"""
        if not self.diagram_layout_path or not self.diagram_layout_path.exists():
            logger.warning("diagramLayout.json not found")
            return False
        
        try:
            with open(self.diagram_layout_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            original_content = content
            
            try:
                diagram_data = json.loads(content)
            except json.JSONDecodeError as e:
                logger.error(f"Failed to parse diagramLayout.json: {e}")
                return False
            
            changes_made = False
            
            # Update nodeIndex values in all diagrams
            if "diagrams" in diagram_data:
                for diagram in diagram_data["diagrams"]:
                    if "nodes" in diagram:
                        for node in diagram["nodes"]:
                            if "nodeIndex" in node and node["nodeIndex"] == old_name:
                                node["nodeIndex"] = new_name
                                changes_made = True
                                logger.info(f"Updated nodeIndex in diagram '{diagram.get('name', 'unnamed')}': '{old_name}' -> '{new_name}'")
            
            if changes_made:
                with open(self.diagram_layout_path, 'w', encoding='utf-8') as f:
                    json.dump(diagram_data, f, indent=2, ensure_ascii=False)
                
                logger.info(f"DiagramLayout.json updated: '{old_name}' -> '{new_name}'")
                return True
            else:
                logger.info("No diagramLayout.json updates needed")
                return False
                
        except Exception as e:
            logger.error(f"Error updating diagramLayout.json: {e}")
            return False
    
    def update_auto_date_tables(self, old_name: str, new_name: str) -> int:
        """Update auto-generated LocalDateTable references"""
        updates_count = 0
        
        for tmdl_file in self.tables_path.glob("LocalDateTable*.tmdl"):
            try:
                with open(tmdl_file, 'r', encoding='utf-8') as f:
                    content = f.read()
                
                original_content = content
                
                # Format for DAX
                dax_formatted_old = self._format_dax_table_name(old_name)
                dax_formatted_new = self._format_dax_table_name(new_name)
                
                # Update Calendar function references with proper DAX quoting
                if old_name != dax_formatted_old:  # old name was quoted
                    content = re.sub(
                        rf"(Calendar\(Date\(Year\(MIN\(){re.escape(dax_formatted_old)}(\[)",
                        rf"\g<1>{dax_formatted_new}\g<2>",
                        content
                    )
                    content = re.sub(
                        rf"(Date\(Year\(MAX\(){re.escape(dax_formatted_old)}(\[)",
                        rf"\g<1>{dax_formatted_new}\g<2>",
                        content
                    )
                else:  # old name was unquoted
                    content = re.sub(
                        rf"(Calendar\(Date\(Year\(MIN\(){re.escape(old_name)}(\[)",
                        rf"\g<1>{dax_formatted_new}\g<2>",
                        content
                    )
                    content = re.sub(
                        rf"(Date\(Year\(MAX\(){re.escape(old_name)}(\[)",
                        rf"\g<1>{dax_formatted_new}\g<2>",
                        content
                    )
                
                if content != original_content:
                    with open(tmdl_file, 'w', encoding='utf-8') as f:
                        f.write(content)
                    updates_count += 1
                    logger.info(f"Updated auto-date table: {tmdl_file.name}")
                    
            except Exception as e:
                logger.error(f"Error updating auto-date table {tmdl_file.name}: {e}")
        
        return updates_count
    
    def rename_tmdl_file(self, old_name: str, new_name: str) -> bool:
        """Rename the actual TMDL file"""
        target_table = self.get_table_by_name(new_name)  # Use new name since table_name was updated
        if not target_table:
            logger.error(f"Cannot find table with new name '{new_name}' for file rename")
            return False
        
        old_file_path = target_table.file_path
        new_file_path = self.tables_path / f"{new_name}.tmdl"
        
        try:
            # Write content to new file
            with open(new_file_path, 'w', encoding='utf-8') as f:
                f.write(target_table.content)
            
            # Remove old file if name changed
            if old_file_path.name != new_file_path.name:
                old_file_path.unlink()
                logger.info(f"FILE RENAMED: {old_file_path.name} -> {new_file_path.name}")
            
            # Update file path in object
            target_table.file_path = new_file_path
            return True
            
        except Exception as e:
            logger.error(f"Error renaming TMDL file: {e}")
            return False
    
    def save_all_modified_files(self) -> int:
        """Save all modified TMDL files"""
        saved_count = 0
        for tmdl_file in self.tmdl_files:
            if tmdl_file.is_modified:
                try:
                    with open(tmdl_file.file_path, 'w', encoding='utf-8') as f:
                        f.write(tmdl_file.content)
                    saved_count += 1
                    logger.info(f"Saved: {tmdl_file.file_path.name}")
                except Exception as e:
                    logger.error(f"Error saving {tmdl_file.file_path.name}: {e}")
        
        return saved_count  

    def validate_rename_success(self, old_name: str, new_name: str) -> Dict[str, Any]:
        """Validate that the rename was successful by checking for remaining old references"""
        validation_results = {
            'success': True,
            'remaining_references': [],
            'files_checked': 0,
            'issues_found': 0
        }
        
        # Check all TMDL files for remaining old references
        for tmdl_file in self.tmdl_files:
            validation_results['files_checked'] += 1
            
            content_to_check = tmdl_file.content
            
            # Remove source table references from validation
            content_to_check = re.sub(r'[A-Za-z0-9_]+_Sheet\s*=\s*Source\{[^}]*\}\[Data\]', '', content_to_check)
            content_to_check = re.sub(r'\[Item="[^"]+"\]', '', content_to_check)
            content_to_check = re.sub(r'\[Worksheet="[^"]+"\]', '', content_to_check)
            content_to_check = re.sub(r'\[Source\.Name="[^"]+"\]', '', content_to_check)
            
            # Check for old table name references (both quoted and unquoted)
            dax_formatted_old = self._format_dax_table_name(old_name)
            old_name_patterns = []
            
            if old_name != dax_formatted_old:  # old name was quoted
                old_name_patterns.extend([
                    rf'\b{re.escape(dax_formatted_old)}\b',
                    rf'{re.escape(dax_formatted_old)}\[',
                ])
            else:  # old name was unquoted
                old_name_patterns.extend([
                    rf'\b{re.escape(old_name)}\b',
                    rf'{re.escape(old_name)}\[',
                ])
            
            for pattern in old_name_patterns:
                matches = re.finditer(pattern, content_to_check, re.IGNORECASE)
                for match in matches:
                    line_num = content_to_check[:match.start()].count('\n') + 1
                    context = content_to_check[max(0, match.start()-50):match.end()+50]
                    validation_results['remaining_references'].append({
                        'file': tmdl_file.file_path.name,
                        'line': line_num,
                        'context': context.strip(),
                        'position': match.start(),
                        'pattern_found': pattern
                    })
                    validation_results['issues_found'] += 1
        
        # Check model.tmdl and relationships.tmdl
        for file_path, file_name in [(self.model_tmdl_path, 'model.tmdl'), (self.relationships_path, 'relationships.tmdl')]:
            if file_path.exists():
                with open(file_path, 'r', encoding='utf-8') as f:
                    file_content = f.read()
                
                validation_results['files_checked'] += 1
                old_name_pattern = rf'\b{re.escape(old_name)}\b'
                matches = re.finditer(old_name_pattern, file_content, re.IGNORECASE)
                
                for match in matches:
                    line_num = file_content[:match.start()].count('\n') + 1
                    context = file_content[max(0, match.start()-50):match.end()+50]
                    validation_results['remaining_references'].append({
                        'file': file_name,
                        'line': line_num,
                        'context': context.strip(),
                        'position': match.start()
                    })
                    validation_results['issues_found'] += 1
        
        validation_results['success'] = validation_results['issues_found'] == 0
        return validation_results
    
    def translate_all_tables(self) -> Dict[str, Any]:
        """
        LEGACY: Apply translations to all tables (single file mode compatibility)
        """
        if not self.translation_mapping:
            logger.error("No translation mapping loaded. Call load_translation_mapping() first.")
            return {'success': False, 'error': 'No translation mapping loaded'}
        
        translation_results = {
            'success': True,
            'tables_translated': [],
            'translation_errors': [],
            'total_translations': 0,
            'backup_path': None
        }
        
        # Create backup before starting
        translation_results['backup_path'] = self.create_backup()
        
        # Get tables that need translation
        tables_to_translate = self.preview_table_translations()
        
        if not tables_to_translate:
            return {
                'success': True, 
                'tables_translated': [], 
                'total_translations': 0, 
                'message': 'No tables found for translation'
            }
        
        logger.info(f"Starting translation of {len(tables_to_translate)} tables")
        
        for old_name, new_name in tables_to_translate.items():
            try:
                logger.info(f"Translating table: '{old_name}' -> '{new_name}'")
                
                result = self.comprehensive_rename_table(
                    old_name, 
                    new_name, 
                    create_backup=False  # Already created backup above
                )
                
                if result['success']:
                    translation_results['tables_translated'].append({
                        'old_name': old_name,
                        'new_name': new_name,
                        'updates': result['updates']
                    })
                    translation_results['total_translations'] += 1
                    logger.info(f"Successfully translated: '{old_name}' -> '{new_name}'")
                else:
                    translation_results['translation_errors'].append({
                        'old_name': old_name,
                        'new_name': new_name,
                        'error': result.get('error', 'Unknown error')
                    })
                    logger.error(f"Failed to translate: '{old_name}' -> '{new_name}': {result.get('error')}")
                
            except Exception as e:
                translation_results['translation_errors'].append({
                    'old_name': old_name,
                    'new_name': new_name,
                    'error': str(e)
                })
                logger.error(f"Exception translating '{old_name}': {e}")
        
        # Overall success if we have translations and no errors
        translation_results['success'] = (
            translation_results['total_translations'] > 0 and 
            len(translation_results['translation_errors']) == 0
        )
        
        logger.info(f"Translation batch complete. Translated: {translation_results['total_translations']}, Errors: {len(translation_results['translation_errors'])}")
        
        return translation_results

    def translate_all_tables_multi_language(self) -> Dict[str, Any]:
        """
        IMPROVED: Apply multi-language translations with better matching and validation
        """
        if not self.translation_mapping:
            logger.error("No translation mapping set. Call set_translation_languages() first.")
            return {
                'success': False, 
                'error': 'No translation mapping set',
                'backup_path': None
            }
        
        translation_results = {
            'success': True,
            'source_language': self.source_language,
            'target_language': self.target_language,
            'tables_translated': [],
            'translation_errors': [],
            'total_translations': 0,
            'backup_path': None,
            'tables_skipped': [],
            'tables_not_found': []
        }
        
        # Create multi-language backup
        translation_results['backup_path'] = self.create_multi_language_backup()
        
        # Check if tables are loaded
        if not self.tmdl_files:
            logger.error("No tables loaded! Call discover_tables() first.")
            return {
                'success': False,
                'error': 'No tables loaded. discover_tables() must be called first.',
                'backup_path': translation_results['backup_path']
            }
        
        # IMPROVED: Better debugging and table matching with fuzzy matching
        logger.info(f"=== IMPROVED TRANSLATION MATCHING ===")
        logger.info(f"Translation mapping keys ({len(self.translation_mapping)}): {list(self.translation_mapping.keys())}")
        logger.info(f"Available table names ({len(self.tmdl_files)}): {[tmdl.table_name for tmdl in self.tmdl_files]}")
        
        # Get tables that need translation with improved matching
        tables_to_translate = {}
        tables_not_matched = []
        
        for tmdl_file in self.tmdl_files:
            table_name = tmdl_file.table_name
            logger.info(f"Checking table: '{table_name}'")
            
            matched = False
            
            # 1. Direct exact match
            if table_name in self.translation_mapping:
                tables_to_translate[table_name] = self.translation_mapping[table_name]
                logger.info(f"✓ Direct match: '{table_name}' -> '{self.translation_mapping[table_name]}'")
                matched = True
            else:
                # 2. Case-insensitive matching
                for trans_key, trans_value in self.translation_mapping.items():
                    if table_name.lower() == trans_key.lower():
                        tables_to_translate[table_name] = trans_value
                        logger.info(f"✓ Case-insensitive match: '{table_name}' -> '{trans_value}'")
                        matched = True
                        break
                
                # 3. Strip quotes and try again
                if not matched:
                    clean_table_name = table_name.strip("'\"")
                    if clean_table_name in self.translation_mapping:
                        tables_to_translate[table_name] = self.translation_mapping[clean_table_name]
                        logger.info(f"✓ Clean name match: '{table_name}' -> '{self.translation_mapping[clean_table_name]}'")
                        matched = True
                
                # 4. Try with cleaned translation keys
                if not matched:
                    for trans_key, trans_value in self.translation_mapping.items():
                        clean_trans_key = trans_key.strip("'\"")
                        if table_name.lower() == clean_trans_key.lower():
                            tables_to_translate[table_name] = trans_value
                            logger.info(f"✓ Clean key match: '{table_name}' -> '{trans_value}'")
                            matched = True
                            break
            
            if not matched:
                tables_not_matched.append(table_name)
                logger.warning(f"✗ No match found for: '{table_name}'")
        
        translation_results['tables_not_found'] = tables_not_matched
        
        logger.info(f"=== FINAL MATCHES: {len(tables_to_translate)} ===")
        for old_name, new_name in tables_to_translate.items():
            logger.info(f"  {old_name} -> {new_name}")
        
        if tables_not_matched:
            logger.info(f"=== UNMATCHED TABLES: {len(tables_not_matched)} ===")
            for unmatched in tables_not_matched:
                logger.info(f"  - {unmatched}")
        
        if not tables_to_translate:
            logger.warning(f"No tables found matching translation mapping for {self.source_language} -> {self.target_language}")
            return {
                'success': True,
                'source_language': self.source_language,
                'target_language': self.target_language,
                'tables_translated': [],
                'translation_errors': [],
                'total_translations': 0,
                'backup_path': translation_results['backup_path'],
                'tables_not_found': tables_not_matched,
                'message': f'No tables found for {self.source_language} -> {self.target_language} translation'
            }
        
        logger.info(f"Starting multi-language translation: {self.source_language} -> {self.target_language}")
        logger.info(f"Translating {len(tables_to_translate)} tables")
        
        for old_name, new_name in tables_to_translate.items():
            try:
                logger.info(f"Translating table: '{old_name}' -> '{new_name}' ({self.source_language} -> {self.target_language})")
                
                # Skip if names are the same
                if old_name == new_name:
                    translation_results['tables_skipped'].append({
                        'old_name': old_name,
                        'new_name': new_name,
                        'reason': 'Same name'
                    })
                    logger.info(f"Skipped (same name): '{old_name}'")
                    continue
                
                result = self.comprehensive_rename_table(
                    old_name,
                    new_name,
                    create_backup=False  # Already created backup above
                )
                
                if result['success']:
                    translation_results['tables_translated'].append({
                        'old_name': old_name,
                        'new_name': new_name,
                        'updates': result['updates']
                    })
                    translation_results['total_translations'] += 1
                    logger.info(f"Successfully translated: '{old_name}' -> '{new_name}'")
                else:
                    translation_results['translation_errors'].append({
                        'old_name': old_name,
                        'new_name': new_name,
                        'error': result.get('error', 'Unknown error')
                    })
                    logger.error(f"Failed to translate: '{old_name}' -> '{new_name}': {result.get('error')}")
                
            except Exception as e:
                translation_results['translation_errors'].append({
                    'old_name': old_name,
                    'new_name': new_name,
                    'error': str(e)
                })
                logger.error(f"Exception translating '{old_name}': {e}")
        
        # Overall success if we have translations and no errors
        translation_results['success'] = (
            translation_results['total_translations'] > 0 and
            len(translation_results['translation_errors']) == 0
        )
        
        logger.info(f"Multi-language translation complete: {self.source_language} -> {self.target_language}")
        logger.info(f"Translated: {translation_results['total_translations']}, Errors: {len(translation_results['translation_errors'])}, Skipped: {len(translation_results.get('tables_skipped', []))}")
        
        # Final step: Comprehensive quoting fix for all translated names
        logger.info("Final step: Comprehensive quoting fix for all translated table names...")
        final_quote_updates = self.fix_translated_table_quoting_comprehensive()
        if final_quote_updates > 0:
            logger.info(f"Applied comprehensive quoting fixes to {final_quote_updates} files")

        return translation_results

    def create_backup(self) -> Path:
        """Create comprehensive backup of all PBIP files"""
        if not self.backup_dir.exists():
            self.backup_dir.mkdir(parents=True)
        
        from datetime import datetime
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_folder = self.backup_dir / f"backup_{timestamp}"
        backup_folder.mkdir()
        
        # Backup all TMDL files
        tables_backup = backup_folder / "tables"
        tables_backup.mkdir()
        for tmdl_file in self.tmdl_files:
            backup_file = tables_backup / tmdl_file.file_path.name
            backup_file.write_text(tmdl_file.content, encoding='utf-8')
        
        # Backup definition files
        definition_backup = backup_folder / "definition"
        definition_backup.mkdir()
        
        definition_files = [
            self.model_tmdl_path,
            self.relationships_path,
        ]
        
        for file_path in definition_files:
            if file_path and file_path.exists():
                backup_file = definition_backup / file_path.name
                copy2(file_path, backup_file)
        
        # Backup report file
        if self.report_json_path and self.report_json_path.exists():
            report_backup = backup_folder / "report"
            report_backup.mkdir()
            backup_file = report_backup / self.report_json_path.name
            copy2(self.report_json_path, backup_file)
        
        # Backup diagramLayout.json
        if self.diagram_layout_path and self.diagram_layout_path.exists():
            backup_file = backup_folder / "diagramLayout.json"
            copy2(self.diagram_layout_path, backup_file)
        
        logger.info(f"Complete backup created: {backup_folder}")
        return backup_folder

def interactive_table_rename_with_translation(pbip_path: str) -> Dict[str, Any]:
    """
    MODIFIED: Enhanced interactive function with multi-language support
    """
    try:
        renamer = EnhancedPBIPTableRenamer(pbip_path)
        
        # Discover tables first
        tables = renamer.discover_tables()
        
        if not tables:
            print("No tables found in the PBIP project!")
            return {'success': False, 'error': 'No tables found'}
        
        print(f"\nDiscovered {len(tables)} tables:")
        for i, table in enumerate(tables, 1):
            print(f"  {i}. {table.table_name}")
        
        # MODIFIED: Ask for translation folder instead of single file
        use_translation = input("\nDo you have translation files? (y/n): ").lower().strip() == 'y'
        
        if use_translation:
            translation_path = input("Enter the path to your translation folder (or single JSON file): ").strip()
            if translation_path and Path(translation_path).exists():
                translation_path_obj = Path(translation_path)
                
                if translation_path_obj.is_dir():
                    # Multi-language folder mode
                    if renamer.load_translation_folder(translation_path):
                        print("Multi-language translation folder loaded successfully!")
                        print(f"Supported languages: {', '.join(renamer.supported_languages)}")
                        
                        # Ask user to select source and target languages
                        print(f"\nAvailable languages: {', '.join(renamer.supported_languages)}")
                        
                        # Auto-detect current language
                        detected_lang = renamer._detect_current_language()
                        print(f"\nAuto-detected current language: {detected_lang} (confidence: {renamer.language_detection_confidence:.1f}%)")
                        
                        use_detected = input(f"Use detected language '{detected_lang}' as source? (y/n): ").lower().strip() == 'y'
                        if use_detected:
                            source_lang = detected_lang
                        else:
                            source_lang = input("Enter source language: ").lower().strip()
                        
                        available_targets = [lang for lang in renamer.supported_languages if lang != source_lang]
                        print(f"\nAvailable target languages: {', '.join(available_targets)}")
                        target_lang = input("Enter target language: ").lower().strip()
                        
                        if renamer.set_translation_languages(source_lang, target_lang):
                            # Show preview
                            tables_to_translate = {}
                            for tmdl_file in renamer.tmdl_files:
                                table_name = tmdl_file.table_name
                                if table_name in renamer.translation_mapping:
                                    tables_to_translate[table_name] = renamer.translation_mapping[table_name]
                            
                            if tables_to_translate:
                                print(f"\nTables to translate ({source_lang} -> {target_lang}):")
                                for old_name, new_name in tables_to_translate.items():
                                    print(f"  • {old_name} -> {new_name}")
                                
                                choice = input(f"\nTranslate all {len(tables_to_translate)} tables automatically? (y/n): ").lower().strip()
                                if choice == 'y':
                                    confirm = input(f"\nConfirm translation of {len(tables_to_translate)} tables? (y/n): ").lower().strip()
                                    if confirm == 'y':
                                        result = renamer.translate_all_tables_multi_language()
                                        return result
                            else:
                                print("No matching tables found for translation.")
                        else:
                            print("Failed to set up translation languages.")
                            
                elif translation_path_obj.is_file():
                    # Legacy single file mode
                    if renamer.load_translation_mapping(translation_path):
                        print("Translation mapping loaded successfully!")
                        
                        # Show translation preview
                        preview = renamer.preview_table_translations()
                        if preview:
                            print(f"\nAvailable translations for tables:")
                            for old_name, new_name in preview.items():
                                print(f"  • {old_name} -> {new_name}")
                            
                            choice = input(f"\nTranslate all {len(preview)} tables automatically? (y/n): ").lower().strip()
                            if choice == 'y':
                                confirm = input(f"\nConfirm translation of {len(preview)} tables? (y/n): ").lower().strip()
                                if confirm == 'y':
                                    result = renamer.translate_all_tables()
                                    return result
                        else:
                            print("No matching tables found for translation.")
                    else:
                        print("Failed to load translation mapping.")
            else:
                print("Invalid translation path.")
        
        # Manual table selection (original functionality)
        while True:
            try:
                choice = input(f"\nEnter table number to rename (1-{len(tables)}) or 'q' to quit: ").strip()
                
                if choice.lower() == 'q':
                    return {'success': False, 'error': 'User cancelled'}
                
                table_index = int(choice) - 1
                if 0 <= table_index < len(tables):
                    old_name = tables[table_index].table_name
                    break
                else:
                    print(f"Please enter a number between 1 and {len(tables)}")
            except ValueError:
                print("Please enter a valid number or 'q' to quit")
        
        # Get new name (check for translation first)
        suggested_name = renamer.translate_table_name(old_name)
        if suggested_name:
            print(f"\nSuggested translation: {old_name} -> {suggested_name}")
            use_suggestion = input("Use this translation? (y/n): ").lower().strip() == 'y'
            if use_suggestion:
                new_name = suggested_name
            else:
                new_name = input(f"Enter new name for table '{old_name}': ").strip()
        else:
            new_name = input(f"Enter new name for table '{old_name}': ").strip()
        
        if not new_name or new_name == old_name:
            return {'success': False, 'error': 'Invalid new name'}
        
        # Check if new name already exists
        if renamer.get_table_by_name(new_name):
            return {'success': False, 'error': f"Table '{new_name}' already exists!"}
        
        # Confirm the change
        print(f"\nCONFIRMATION:")
        print(f"  Old table name: {old_name}")
        print(f"  New table name: {new_name}")
        
        if suggested_name and new_name == suggested_name:
            print(f"  Translation: Yes (from loaded mapping)")
        
        confirm = input(f"\nProceed with rename? (y/n): ").lower().strip()
        
        if confirm != 'y':
            return {'success': False, 'error': 'User cancelled'}
        
        # Perform comprehensive rename
        result = renamer.comprehensive_rename_table(
            old_name, 
            new_name, 
            create_backup=True
        )
        
        # Validate the rename
        if result['success']:
            validation = renamer.validate_rename_success(old_name, new_name)
            result['validation'] = validation
        
        return result
        
    except Exception as e:
        logger.error(f"Error in rename operation: {e}")
        return {
            'success': False,
            'error': str(e)
        }

def rename_table_with_translation_support(pbip_path: str, old_name: str = None, new_name: str = None, 
                                        translation_path: Optional[str] = None, 
                                        report_path: Optional[str] = None) -> Dict[str, Any]:
    """
    MODIFIED: Direct function to rename a table with MULTI-LANGUAGE translation support
    """
    try:
        renamer = EnhancedPBIPTableRenamer(pbip_path)
        
        # Set custom paths if provided
        renamer.set_custom_paths(report_path)
        
        # MODIFIED: Handle both single file and folder translation paths
        if translation_path:
            translation_path_obj = Path(translation_path)
            if translation_path_obj.is_dir():
                # It's a folder - use multi-language mode
                if not renamer.load_translation_folder(translation_path):
                    raise ValueError(f"Failed to load translation folder: {translation_path}")
                    
                # If no specific table names, translate all available
                if not old_name and not new_name:
                    # Auto-detect current language and ask for target
                    logger.info("No specific table names provided. Using multi-language auto-translation.")
                    # For now, let's assume English to first available non-English language
                    available_langs = [lang for lang in renamer.supported_languages if lang != 'english']
                    if available_langs:
                        target_lang = available_langs[0]  # Use first available target language
                        if renamer.auto_detect_and_set_target_language(target_lang):
                            return renamer.translate_all_tables_multi_language()
                    else:
                        raise ValueError("No target languages available for translation")
            else:
                # It's a single file - use legacy mode
                renamer.load_translation_mapping(translation_path)
        
        # Discover tables
        tables = renamer.discover_tables()
        logger.info(f"Discovered tables: {[t.table_name for t in tables]}")
        
        # If no specific table names provided, translate all available (legacy mode)
        if not old_name and not new_name and translation_path and not Path(translation_path).is_dir():
            logger.info("No specific table names provided. Translating all available tables.")
            return renamer.translate_all_tables()  # This should be the legacy method
        
        # Check if old name exists
        target_table = renamer.get_table_by_name(old_name)
        if not target_table:
            raise ValueError(f"Table '{old_name}' not found. Available tables: {renamer.list_tables()}")
        
        # Use translation if new_name not provided
        if not new_name and translation_path:
            new_name = renamer.translate_table_name(old_name)
            if not new_name:
                raise ValueError(f"No translation found for table '{old_name}'")
            logger.info(f"Using translation: {old_name} -> {new_name}")
        
        if not new_name:
            raise ValueError("New table name must be provided")
        
        # Check if new name already exists
        if renamer.get_table_by_name(new_name):
            raise ValueError(f"Table '{new_name}' already exists!")
        
        logger.info(f"Renaming table: '{old_name}' -> '{new_name}'")
        
        # Perform comprehensive rename
        result = renamer.comprehensive_rename_table(
            old_name, 
            new_name, 
            create_backup=True
        )
        
        # Validate the rename
        if result['success']:
            validation = renamer.validate_rename_success(old_name, new_name)
            result['validation'] = validation
            
            if validation['success']:
                logger.info("VALIDATION PASSED: No remaining old references found")
            else:
                logger.warning(f"VALIDATION WARNING: {validation['issues_found']} remaining references found")
                for ref in validation['remaining_references']:
                    logger.warning(f"  - {ref['file']} line {ref['line']}: {ref['context'][:100]}...")
        
        return result
        
    except Exception as e:
        logger.error(f"Error in rename operation: {e}")
        return {
            'success': False,
            'error': str(e),
            'old_name': old_name,
            'new_name': new_name
        }

def main():
    """FIXED: Main function ensuring tables are discovered before translation"""
    print("=" * 70)
    print("ENHANCED PBIP TABLE RENAMER WITH MULTI-LANGUAGE TRANSLATION SUPPORT")
    print("=" * 70)
    print("This tool renames tables in your PBIP project with:")
    print("  • Multi-language translation support (English as pivot)")
    print("  • Translation folder support (multiple JSON files)")
    print("  • Unicode name support (Hindi, Chinese, Arabic, etc.)")
    print("  • Enhanced M Query handling")
    print("  • Comprehensive PBIP updates")
    print("  • Automatic backups")
    print("  • Validation checking")
    print("  • FIXED: Proper DAX quoting for non-ASCII table names")
    print()
    
    # Get PBIP path
    while True:
        pbip_path = input("Enter the path to your PBIP folder: ").strip()
        if pbip_path:
            pbip_path = pbip_path.strip('"').strip("'")
            if Path(pbip_path).exists():
                break
            else:
                print("Path does not exist. Please try again.")
        else:
            print("Path cannot be empty!")
    
    # Ask about translation mode
    print(f"\nMODE SELECTION:")
    print("1. Manual rename (specify table names)")
    print("2. Multi-language translation mode (use translation folder)")
    print("3. Legacy translation mode (single JSON file)")
    print("4. Interactive mode (browse and select)")
    
    while True:
        mode = input("Select mode (1/2/3/4): ").strip()
        if mode in ['1', '2', '3', '4']:
            break
        print("Please enter 1, 2, 3, or 4")
    
    if mode == '4':
        # Interactive mode
        result = interactive_table_rename_with_translation(pbip_path)
        
    elif mode == '2':
        # Multi-language translation mode
        translation_folder = input("Enter the path to your translation folder: ").strip()
        if not translation_folder or not Path(translation_folder).exists():
            print("Error: Invalid translation folder path!")
            return
        
        try:
            renamer = EnhancedPBIPTableRenamer(pbip_path)
            
            # CRITICAL FIX: Discover tables FIRST
            print("Discovering tables...")
            tables = renamer.discover_tables()
            print(f"Found {len(tables)} tables: {[t.table_name for t in tables]}")
            
            if not tables:
                print("Error: No tables found in PBIP project!")
                return
            
            if not renamer.load_translation_folder(translation_folder):
                print("Error: Failed to load translation folder!")
                return
            
            print(f"Loaded translation support for: {', '.join(renamer.supported_languages)}")
            
            # Auto-detect current language
            detected_lang = renamer._detect_current_language()
            print(f"Auto-detected current language: {detected_lang} (confidence: {renamer.language_detection_confidence:.1f}%)")
            
            # Allow user to override detection if confidence is low
            if renamer.language_detection_confidence < 15.0:
                print(f"⚠️ Low detection confidence! You may want to manually select the source language.")
                override = input(f"Override detected language '{detected_lang}'? (y/n): ").strip().lower()
                if override == 'y':
                    print(f"Available languages: {', '.join(renamer.supported_languages)}")
                    manual_lang = input("Enter the correct source language: ").strip().lower()
                    if manual_lang in renamer.supported_languages:
                        detected_lang = manual_lang
                        print(f"Using manually selected language: {detected_lang}")
                    else:
                        print(f"Invalid language. Using detected: {detected_lang}")
            
            # Get target language
            available_targets = [lang for lang in renamer.supported_languages if lang != detected_lang]
            print(f"Available target languages: {', '.join(available_targets)}")
            
            target_lang = input("Enter target language: ").strip().lower()
            if target_lang not in available_targets:
                print(f"Error: '{target_lang}' not available. Choose from: {', '.join(available_targets)}")
                return
            
            # Set up translation
            if renamer.set_translation_languages(detected_lang, target_lang):
                result = renamer.translate_all_tables_multi_language()
            else:
                print("Error: Failed to set up translation languages!")
                return
                
        except Exception as e:
            print(f"Error: {e}")
            return
        
    elif mode == '3':
        # Legacy single file mode
        translation_path = input("Enter the path to your translation JSON file: ").strip()
        if not translation_path or not Path(translation_path).exists():
            print("Error: Invalid translation file path!")
            return
        
        result = rename_table_with_translation_support(
            pbip_path=pbip_path,
            translation_path=translation_path
        )
        
    else:
        # Manual mode
        old_name = input("Enter current table name: ").strip()
        if not old_name:
            print("Error: Current table name cannot be empty!")
            return
        
        new_name = input("Enter new table name: ").strip()
        if not new_name:
            print("Error: New table name cannot be empty!")
            return
        
        if old_name == new_name:
            print("Error: New name must be different from the old name!")
            return
        
        # Optional translation file/folder
        translation_path = input("Enter translation folder/file path (optional, press Enter to skip): ").strip()
        if translation_path and not Path(translation_path).exists():
            print("Warning: Translation path does not exist. Proceeding without translation.")
            translation_path = None
        
        result = rename_table_with_translation_support(
            pbip_path=pbip_path,
            old_name=old_name,
            new_name=new_name,
            translation_path=translation_path
        )
    
    # FIXED: Display results with proper backup_path handling
    print("\n" + "=" * 70)
    print("OPERATION RESULTS")
    print("=" * 70)
    
    if result.get('success', False):
        if 'total_translations' in result:
            # Batch translation results
            print("✓ BATCH TRANSLATION SUCCESSFUL!")
            print(f"Translation: {result.get('source_language', 'unknown')} -> {result.get('target_language', 'unknown')}")
            print(f"Tables translated: {result['total_translations']}")
            
            if result['total_translations'] > 0:
                for translated in result.get('tables_translated', []):
                    print(f"  ✓ {translated['old_name']} -> {translated['new_name']}")
            else:
                print("  ℹ️ No tables matched the translation mapping")
            
            if result.get('translation_errors'):
                print(f"\nErrors: {len(result['translation_errors'])}")
                for error in result['translation_errors']:
                    print(f"  ✗ {error['old_name']}: {error['error']}")
        else:
            # Single table results
            print("✓ RENAME SUCCESSFUL!")
            print(f"Renamed: {result.get('old_name', 'unknown')} -> {result.get('new_name', 'unknown')}")
            
            if result.get('is_translation'):
                print("✓ Translation applied from mapping file")
            
            if 'updates' in result:
                print("\nPBIP Updates applied:")
                for component, updated in result['updates'].items():
                    status = "✓" if updated else "○"
                    print(f"  {status} {component}")
        
        # FIXED: Handle backup_path safely
        backup_path = result.get('backup_path')
        if backup_path:
            print(f"\nBackup created at: {backup_path}")
        else:
            print(f"\nNo backup was created.")
            
        print("\n✓ Your PBIP project has been processed successfully!")
        print("✓ Multi-language translations and Unicode table names are supported!")
        print("✓ DAX formulas with non-ASCII table names are properly quoted!")
        
    else:
        print("✗ OPERATION FAILED!")
        print(f"Error: {result.get('error', 'Unknown error')}")

if __name__ == "__main__":
    main()