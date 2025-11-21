import os
import json
import re
import pandas as pd
from pathlib import Path
import logging
from datetime import datetime
import shutil
from openpyxl import load_workbook
from openpyxl.utils.dataframe import dataframe_to_rows
import urllib.parse

try:
    import openpyxl
except ImportError:
    print("Warning: openpyxl package is required for Excel operations.")
    print("Install it using: pip install openpyxl")
    exit(1)

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class PowerBIColumnTranslator:
    def __init__(self):
        self.pbip_path = ""
        self.semantic_model_path = None
        self.report_path = None
        self.backup_created = False
        self.translation_map = {}
        self.reverse_translation_map = {}  
        self.translation_json_path = None
        # NEW: Multi-language support properties
        self.all_translation_maps = {}      # Store all loaded translation files
        self.supported_languages = []       # ['english', 'hindi', 'french']
        self.current_language = None        # Detected current language
        self.source_language = None         # User selected source
        self.target_language = None         # User selected target
        self.translation_folder_path = None
        self.language_detection_confidence = 0.0

        self.hierarchy_suffixes = {
        # 'hindi': 'हायरार्की',
        # 'french': 'Hiérarchie', 
        'english': 'Hierarchy',
        # 'spanish': 'Jerarquía',
        # 'german': 'Hierarchie',
        # 'italian': 'Gerarchia',
        # 'portuguese': 'Hierarquia',
        # 'russian': 'Иерархия',
        # 'chinese': '层次结构',
        # 'japanese': 'ヒエラルキー'
    }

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
                    
                    # Parse filename to determine languages (e.g., en_fr_col.json -> english to french)
                    filename = json_file.stem.lower()
                    if '_' in filename:
                        parts = filename.split('_')
                        if len(parts) >= 2:
                            source_lang_code = parts[0]
                            target_lang_code = parts[1]
                            
                            # Map language codes to full names
                            lang_mapping = {
                                'en': 'english',
                                'hn': 'hindi', 
                                'hi': 'hindi',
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

    def clean_mixed_hierarchy_name(self, hierarchy_name: str) -> str:
        """Clean hierarchy names that contain mixed language suffixes"""
        cleaned_name = hierarchy_name
        
        # Remove all known hierarchy suffixes except the target one
        target_suffix = self.get_hierarchy_suffix(self.target_language)
        
        for lang, suffix in self.hierarchy_suffixes.items():
            if lang != self.target_language and suffix in cleaned_name:
                # Replace the old suffix with target suffix
                cleaned_name = cleaned_name.replace(suffix, target_suffix)
                logger.info(f"Cleaned mixed hierarchy: {hierarchy_name} -> {cleaned_name}")
        
        return cleaned_name

    # NEW FUNCTION 3: Detect current language
    def _detect_current_language(self) -> str:
        """Analyze TMDL files to detect the current language of column names"""
        try:
            tables_folder = self.semantic_model_path / "definition" / "tables"
            tmdl_files = list(tables_folder.glob("*.tmdl"))
            
            if not tmdl_files:
                logger.warning("No TMDL files found for language detection")
                return 'english'  # Default assumption
            
            # Collect column names and hierarchy names from TMDL files
            found_columns = set()
            found_hierarchies = set()
            
            for tmdl_file in tmdl_files[:3]:  # Check first 3 files for performance
                try:
                    with open(tmdl_file, 'r', encoding='utf-8') as f:
                        content = f.read()
                    
                    lines = content.split('\n')
                    for line in lines:
                        line = line.strip()
                        
                        # Extract column names
                        if line.startswith('column '):
                            # Extract column name, handle quoted names
                            col_match = re.match(r'column\s+["\']?([^"\'\s]+)["\']?', line)
                            if col_match:
                                found_columns.add(col_match.group(1))
                        
                        # Extract name properties
                        elif line.startswith('name:'):
                            name_match = re.match(r'name:\s*["\']?([^"\'\s]+)["\']?', line)
                            if name_match:
                                found_columns.add(name_match.group(1))
                        
                        # Extract hierarchy names
                        elif line.startswith('hierarchy '):
                            hierarchy_match = re.match(r"hierarchy\s+'([^']+)'", line)
                            if hierarchy_match:
                                found_hierarchies.add(hierarchy_match.group(1))
                
                except Exception as e:
                    logger.warning(f"Error reading {tmdl_file} for language detection: {e}")
                    continue
            
            if not found_columns and not found_hierarchies:
                logger.warning("No column names or hierarchies found for language detection")
                return 'english'
            
            # Enhanced language detection that considers hierarchy suffixes
            language_scores = {}
            
            for lang in self.supported_languages:
                score = 0
                total_possible = 0
                
                # Check direct mappings from this language to English
                lang_to_eng_key = f"{lang}_to_english"
                eng_to_lang_key = f"english_to_{lang}"
                
                # Check if columns are in this language
                if lang_to_eng_key in self.all_translation_maps:
                    lang_terms = set(self.all_translation_maps[lang_to_eng_key].keys())
                    matches = found_columns.intersection(lang_terms)
                    score += len(matches) * 3  # Higher weight for exact column matches
                    total_possible += len(lang_terms)
                
                if eng_to_lang_key in self.all_translation_maps:
                    lang_terms = set(self.all_translation_maps[eng_to_lang_key].values())
                    matches = found_columns.intersection(lang_terms)
                    score += len(matches) * 3
                    total_possible += len(lang_terms)
                
                # Check hierarchy suffixes - NEW ENHANCEMENT
                hierarchy_suffix = self.hierarchy_suffixes.get(lang, 'Hierarchy')
                for hierarchy_name in found_hierarchies:
                    if hierarchy_suffix in hierarchy_name:
                        score += 2  # Significant boost for hierarchy suffix match
                        logger.info(f"Found {lang} hierarchy suffix '{hierarchy_suffix}' in '{hierarchy_name}'")
                
                # Also check for partial matches (word boundaries)
                for col_name in found_columns:
                    if lang_to_eng_key in self.all_translation_maps:
                        for lang_term in self.all_translation_maps[lang_to_eng_key].keys():
                            if col_name in lang_term or lang_term in col_name:
                                score += 0.5
                    
                    if eng_to_lang_key in self.all_translation_maps:
                        for lang_term in self.all_translation_maps[eng_to_lang_key].values():
                            if col_name in lang_term or lang_term in col_name:
                                score += 0.5
                
                # Calculate confidence percentage
                base_score = max(1, total_possible)  # Avoid division by zero
                confidence = (score / base_score) * 100
                language_scores[lang] = confidence
            
            # Find the language with highest confidence
            if language_scores:
                detected_lang = max(language_scores, key=language_scores.get)
                self.language_detection_confidence = language_scores[detected_lang]
                
                logger.info(f"Language detection scores: {language_scores}")
                logger.info(f"Detected language: {detected_lang} (confidence: {self.language_detection_confidence:.1f}%)")
                
                return detected_lang
            else:
                logger.warning("Could not detect language, defaulting to English")
                return 'english'
                
        except Exception as e:
            logger.error(f"Error during language detection: {e}")
            return 'english'

    def _build_translation_chain(self, source_lang: str, target_lang: str) -> dict:
        """Build translation mapping using English as pivot for non-English to non-English translations"""
        try:
            if source_lang == target_lang:
                logger.warning(f"Source and target languages are the same: {source_lang}")
                return {}
            
            # Case 1: Direct English-based mapping (english -> target or target -> english)
            if source_lang == 'english':
                direct_key = f"english_to_{target_lang}"
                if direct_key in self.all_translation_maps:
                    logger.info(f"Using direct mapping: english -> {target_lang}")
                    base_mapping = self.all_translation_maps[direct_key].copy()
                else:
                    logger.error(f"No direct English to {target_lang} mapping found")
                    return {}
                    
            elif target_lang == 'english':
                reverse_key = f"{source_lang}_to_english"
                if reverse_key in self.all_translation_maps:
                    logger.info(f"Using reverse mapping: {source_lang} -> english")
                    base_mapping = self.all_translation_maps[reverse_key].copy()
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
                    logger.error(f"Required files: {source_lang}_to_english and english_to_{target_lang}")
                    return {}
                
                logger.info(f"Chaining translation: {source_lang} -> english -> {target_lang}")
                
                source_to_eng = self.all_translation_maps[source_to_eng_key]
                eng_to_target = self.all_translation_maps[eng_to_target_key]
                
                # Build chained mapping: source_lang -> english -> target_lang
                base_mapping = {}
                successful_chains = 0
                
                for source_term, english_term in source_to_eng.items():
                    if english_term in eng_to_target:
                        base_mapping[source_term] = eng_to_target[english_term]
                        successful_chains += 1
                    else:
                        logger.debug(f"No {target_lang} translation found for English term: {english_term}")
                
                logger.info(f"Chained {successful_chains} terms through English pivot")
            
            if not base_mapping:
                logger.error(f"No translation mapping could be built for {source_lang} -> {target_lang}")
                return {}
            
            # Enhanced mapping with hierarchy-specific translations
            enhanced_mapping = base_mapping.copy()
            source_suffix = self.hierarchy_suffixes.get(source_lang, 'Hierarchy')
            target_suffix = self.hierarchy_suffixes.get(target_lang, 'Hierarchy')
            
            # Add hierarchy suffix translations
            if source_suffix != target_suffix:
                enhanced_mapping[source_suffix] = target_suffix
                logger.info(f"Added hierarchy suffix mapping: {source_suffix} -> {target_suffix}")
            
            # Create hierarchy patterns for each base term
            hierarchy_patterns = []
            for source_term, target_term in base_mapping.items():
                # Pattern 1: term + space + hierarchy suffix
                source_hier1 = f"{source_term} {source_suffix}"
                target_hier1 = f"{target_term}_{target_suffix}"
                hierarchy_patterns.append((source_hier1, target_hier1))
                
                # Pattern 2: term + underscore + hierarchy suffix  
                source_hier2 = f"{source_term}_{source_suffix}"
                target_hier2 = f"{target_term}_{target_suffix}"
                hierarchy_patterns.append((source_hier2, target_hier2))
            
            # Add all hierarchy patterns to the enhanced mapping
            for source_hier, target_hier in hierarchy_patterns:
                enhanced_mapping[source_hier] = target_hier
            
            logger.info(f"Built translation mapping with {len(enhanced_mapping)} entries (including hierarchy patterns)")
            return enhanced_mapping
            
        except Exception as e:
            logger.error(f"Error building translation chain: {e}")
            return {}
    
    def _load_translation_map(self, json_path: str) -> None:
        """Load translation mapping from a JSON file (fallback for single file mode)"""
        try:
            with open(json_path, 'r', encoding='utf-8') as f:
                self.translation_map = json.load(f)
            self.translation_json_path = json_path
            
            self.reverse_translation_map = {v: k for k, v in self.translation_map.items()}
            
            logger.info(f"Loaded translation map from {json_path} with {len(self.translation_map)} entries")
        except FileNotFoundError:
            raise FileNotFoundError(f"Translation JSON not found at: {json_path}")
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON in translation file: {e}")

    def get_user_inputs(self):
        """Get inputs with English-base multi-language support and auto-detection"""
        print("=" * 60)
        print("Power BI Multi-Language Column Translator (English Base)")
        print("=" * 60)
        print("This tool uses English as the base language for all translations.")
        print("Required translation files: eng_xx.json (e.g., eng_hn.json, eng_fr.json)")
        print("Indirect translations (hn->fr) will chain through English automatically.")
        print()

        # Get PBIP path
        while True:
            self.pbip_path = input("Enter the path to your PBIP report folder: ").strip().strip('"')
            pbip_path_obj = Path(self.pbip_path)

            if pbip_path_obj.exists():
                semantic_folders = list(pbip_path_obj.glob("*.SemanticModel"))
                if semantic_folders:
                    self.semantic_model_path = semantic_folders[0]
                    print(f"Found semantic model: {self.semantic_model_path.name}")
                    break
                else:
                    print("No .SemanticModel folder found in this directory")
                    continue
            else:
                print(f"Path not found: {self.pbip_path}")
                print("Please check the path and try again")
                continue

        report_folders = list(pbip_path_obj.glob("*.Report"))
        if report_folders:
            self.report_path = report_folders[0]
            print(f"Found report: {self.report_path.name}")

        # Get translation folder path
        default_translation_folder = Path.cwd() / 'translations'
        translation_prompt = f"Enter translation folder path [{default_translation_folder}]: "
        translation_folder_path = input(translation_prompt).strip().strip('"')
        if not translation_folder_path:
            translation_folder_path = str(default_translation_folder)

        # Load English-based translation files
        try:
            self._load_all_translation_files(translation_folder_path)
        except Exception as e:
            print(f"Error loading translation files: {e}")
            print("Please ensure you have English-based translation files (eng_xx.json format)")
            return

        # Check if we have enough translation files
        if len(self.supported_languages) < 2:
            print("Error: At least one English-based translation file is required")
            print("Expected files: eng_hn.json, eng_fr.json, etc.")
            return

        # Auto-detect current language
        print("\nDetecting current language...")
        self.current_language = self._detect_current_language()
        
        print(f"\nDetected current language: {self.current_language.upper()}")
        if self.language_detection_confidence > 0:
            print(f"Detection confidence: {self.language_detection_confidence:.1f}%")
        
        # Confirm detected language
        confirm_lang = input(f"Is this correct? (y/n) [{('y' if self.language_detection_confidence > 70 else 'n')}]: ").strip().lower()
        default_confirm = 'y' if self.language_detection_confidence > 70 else 'n'
        if not confirm_lang:
            confirm_lang = default_confirm
        
        if confirm_lang != 'y':
            print(f"\nAvailable languages: {', '.join(self.supported_languages)}")
            while True:
                manual_lang = input("Enter the current language: ").strip().lower()
                if manual_lang in self.supported_languages:
                    self.current_language = manual_lang
                    break
                else:
                    print(f"Language '{manual_lang}' not supported. Available: {', '.join(self.supported_languages)}")

        self.source_language = self.current_language

        # Choose target language
        available_targets = [lang for lang in self.supported_languages if lang != self.source_language]
        print(f"\nAvailable target languages: {', '.join(available_targets)}")
        
        while True:
            target_lang = input("Enter target language: ").strip().lower()
            if target_lang in available_targets:
                self.target_language = target_lang
                break
            else:
                print(f"Language '{target_lang}' not available. Choose from: {', '.join(available_targets)}")

        # Build the translation mapping
        print(f"\nBuilding translation mapping: {self.source_language} -> {self.target_language}")
        if self.source_language != 'english' and self.target_language != 'english':
            print(f"Using English as pivot: {self.source_language} -> english -> {self.target_language}")
        
        self.translation_map = self._build_translation_chain(self.source_language, self.target_language)
        
        if not self.translation_map:
            print("Error: Could not build translation mapping")
            print("Please ensure you have the required English-based translation files:")
            if self.source_language != 'english':
                print(f"  - {self.source_language}_to_english mapping")
            if self.target_language != 'english':
                print(f"  - english_to_{self.target_language} mapping")
            return
        
        self.reverse_translation_map = {v: k for k, v in self.translation_map.items()}

        print(f"\n--- Configuration ---")
        print(f"PBIP Path: {self.pbip_path}")
        print(f"Source Language: {self.source_language.upper()}")
        print(f"Target Language: {self.target_language.upper()}")
        print(f"Translation entries: {len(self.translation_map)}")
        print(f"Translation folder: {self.translation_folder_path}")
        
        if self.source_language != 'english' and self.target_language != 'english':
            print(f"Translation method: Chained through English")
        else:
            print(f"Translation method: Direct English-based mapping")

    # MODIFIED FUNCTION: Enhanced create_backup with language info
    def create_backup(self):
        """Create backup of important files with language information"""
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            source_short = self.source_language[:2] if self.source_language else "src"
            target_short = self.target_language[:2] if self.target_language else "tgt"
            
            backup_folder = Path(self.pbip_path) / f"backup_translate_{source_short}_to_{target_short}_{timestamp}"
            backup_folder.mkdir(exist_ok=True)

            if self.semantic_model_path:
                semantic_backup = backup_folder / "SemanticModel"
                shutil.copytree(self.semantic_model_path, semantic_backup)
                logger.info(f"Backed up semantic model to {semantic_backup}")

            if self.report_path:
                report_backup = backup_folder / "Report"
                shutil.copytree(self.report_path, report_backup)
                logger.info(f"Backed up report to {report_backup}")

            # Save translation info
            translation_info = {
                "source_language": self.source_language,
                "target_language": self.target_language,
                "detection_confidence": self.language_detection_confidence,
                "translation_count": len(self.translation_map),
                "timestamp": timestamp,
                "supported_languages": self.supported_languages
            }
            
            info_file = backup_folder / "translation_info.json"
            with open(info_file, 'w', encoding='utf-8') as f:
                json.dump(translation_info, f, indent=2, ensure_ascii=False)

            self.backup_created = True
            logger.info(f"Complete backup created: {backup_folder}")
            return backup_folder

        except Exception as e:
            logger.error(f"Failed to create backup: {e}")
            return None

    def is_source_reference_line(self, line):
        """Check if a line contains source data references that should be preserved"""
        source_indicators = [
            'Source =',
            'Source{',
            '.xlsx',
            '.csv',
            '[Data]',
            'Excel.Workbook',
            'Csv.Document',
            'Worksheet=',
            'File.Contents',
            'sourceColumn:',  # Critical: preserve source column references
            'Promoted Headers',
            'Changed Type',
            '#"',  # M query step names
            'Table.TransformColumnTypes',
            'Table.PromoteHeaders',
            'Table.RenameColumns',
            'let',  # M query start
            'in ',  # M query end
            '= Table.',  # Table operations
            '= #"'  # Step references
        ]

        line_stripped = line.strip()
        return any(indicator in line_stripped for indicator in source_indicators)

    def is_in_partition_section(self, lines, current_index):
        """Check if current line is within a partition (M query) section"""
        for i in range(current_index, -1, -1):
            line = lines[i].strip()
            if line.startswith('partition '):
                return True
            elif line.startswith('column ') or line.startswith('measure ') or line.startswith('table '):
                return False
        return False

    def safe_column_name(self, name: str) -> str:
        """Return column name without adding quotes (prevent visuals from breaking)."""
        return name

    def decode_unicode_escapes(self, text):
        """Decode unicode escape sequences in filter strings"""
        try:
            if '\\\\u' in text:
                text = text.replace('\\\\u', '\\u')
            
            return text.encode('utf-8').decode('unicode_escape')
        except Exception as e:
            logger.warning(f"Could not decode unicode escapes in: {text}, error: {e}")
            return text

    def encode_unicode_escapes(self, text):
        """Encode unicode characters to escape sequences for JSON"""
        try:
            result = ""
            for char in text:
                if ord(char) > 127:
                    result += f"\\\\u{ord(char):04x}"
                else:
                    result += char
            return result
        except Exception as e:
            logger.warning(f"Could not encode unicode escapes for: {text}, error: {e}")
            return text

    def translate_filter_expression_deep(self, obj, path="root"):
        """Deep translation of filter expressions with proper handling of nested structures"""
        if isinstance(obj, dict):
            new_obj = {}
            
            for key, value in obj.items():
                if key == "Entity" and isinstance(value, str):
                    decoded_entity = self.decode_unicode_escapes(value)
                    
                    translated = False
                    for old_name, new_name in self.translation_map.items():
                        if decoded_entity == old_name or decoded_entity.endswith(f"_{old_name}") or old_name in decoded_entity:
                            new_obj[key] = self.encode_unicode_escapes(new_name)
                            logger.info(f"Translated Entity at {path}: {decoded_entity} → {new_name}")
                            translated = True
                            break
                    
                    if not translated:
                        new_obj[key] = value
                        
                elif key == "Property" and isinstance(value, str):
                    translated = False
                    for old_name, new_name in self.translation_map.items():
                        if value == old_name:
                            new_obj[key] = new_name
                            logger.info(f"Translated Property at {path}: {old_name} → {new_name}")
                            translated = True
                            break
                    
                    if not translated:
                        new_obj[key] = value
                        
                else:
                    new_obj[key] = self.translate_filter_expression_deep(value, f"{path}.{key}")
                    
            return new_obj
            
        elif isinstance(obj, list):
            return [self.translate_filter_expression_deep(item, f"{path}[{i}]") 
                for i, item in enumerate(obj)]
        else:
            return obj

    def update_visual_filters_enhanced(self, visual_config):
        """Enhanced filter update with deep translation support"""
        filters_updated = False
        
        if 'filters' in visual_config and visual_config['filters']:
            try:
                # Parse the filters JSON string
                if isinstance(visual_config['filters'], str):
                    if visual_config['filters'].strip() == "[]":
                        return False  # Empty filters
                    filters = json.loads(visual_config['filters'])
                else:
                    filters = visual_config['filters']
                
                # Deep translate each filter
                updated_filters = []
                for i, filter_item in enumerate(filters):
                    updated_filter = self.translate_filter_expression_deep(filter_item, f"filter[{i}]")
                    updated_filters.append(updated_filter)
                    
                    # Check if anything changed
                    if json.dumps(updated_filter, sort_keys=True) != json.dumps(filter_item, sort_keys=True):
                        filters_updated = True
                
                # Update the filters back to JSON string if it was originally a string
                if isinstance(visual_config['filters'], str):
                    visual_config['filters'] = json.dumps(updated_filters, ensure_ascii=False, separators=(',', ':'))
                else:
                    visual_config['filters'] = updated_filters
                    
            except json.JSONDecodeError as e:
                logger.warning(f"Could not parse filter JSON: {e}")
            except Exception as e:
                logger.warning(f"Error updating filters: {e}")
        
        return filters_updated

    def is_m_query_section(self, lines, current_index):
        """Check if current line is within an M query section that should preserve original column names"""
        # First check if this is a calculated table partition
        if self.is_calculated_table_partition(lines, current_index):
            return False  # Calculated tables should translate column references
        
        # Look backwards to find if we're in a regular M query partition
        for i in range(current_index, max(0, current_index - 30), -1):
            line = lines[i].strip()
            if line.startswith('partition '):
                # Now check if we're still within this partition's M query
                for j in range(i + 1, min(len(lines), current_index + 10)):
                    check_line = lines[j].strip()
                    if check_line.startswith(('table ', 'column ', 'measure ', 'hierarchy ')):
                        return False  # We've left the partition section
                return True
            elif line.startswith(('table ', 'column ', 'measure ', 'hierarchy ')) and i < current_index:
                return False
        return False

    def is_calculated_table_partition(self, lines, current_index):
        """Check if we're in a calculated table partition (not a source data partition)"""
        # Look backwards to find the partition line
        for i in range(current_index, max(0, current_index - 10), -1):
            line = lines[i].strip()
            if line.startswith('partition ') and '= calculated' in line:
                return True
            elif line.startswith('partition ') and '= calculated' not in line:
                return False
        return False

    def translate_selectcolumns_expression(self, content):
        """Translate column names in SELECTCOLUMNS expressions - both output names and column references"""
        translation_count = 0
        
        # Pattern to match SELECTCOLUMNS with its full content
        selectcolumns_pattern = r'SELECTCOLUMNS\s*\([^)]+(?:\([^)]*\)[^)]*)*\)'
        
        def replace_in_selectcolumns(match):
            nonlocal translation_count
            selectcolumns_content = match.group(0)
            original_content = selectcolumns_content
            
            for old_name, new_name in self.translation_map.items():
                # Pattern 1: Translate output column names (first parameter in each pair)
                # Match: "OutputColumnName", Table[ColumnName]
                output_pattern = rf'"({re.escape(old_name)})"(\s*,\s*[A-Za-z0-9_]+\[[^\]]+\])'
                selectcolumns_content = re.sub(
                    output_pattern, 
                    f'"{new_name}"\\2', 
                    selectcolumns_content, 
                    flags=re.IGNORECASE
                )
                
                # Pattern 2: Translate column references (second parameter in each pair)
                # Match: Table[ColumnName] where ColumnName needs translation
                column_ref_pattern = rf'([A-Za-z0-9_]+)\[{re.escape(old_name)}\]'
                selectcolumns_content = re.sub(
                    column_ref_pattern, 
                    f'\\1[{new_name}]', 
                    selectcolumns_content, 
                    flags=re.IGNORECASE
                )
            
            if selectcolumns_content != original_content:
                translation_count += 1
                logger.info(f"Translated SELECTCOLUMNS expression")
                
            return selectcolumns_content
        
        updated_content = re.sub(selectcolumns_pattern, replace_in_selectcolumns, content, flags=re.IGNORECASE | re.DOTALL)
        return updated_content, translation_count

    def get_hierarchy_suffix(self, target_language: str) -> str:
        """Get appropriate hierarchy suffix for target language"""
        return self.hierarchy_suffixes.get(target_language, 'Hierarchy')

    def update_tmdl_files(self):
        """Enhanced update of .tmdl files with better DAX expression handling in measures and calculated columns"""
        logger.info("Updating .tmdl files with enhanced translation map...")

        tables_folder = self.semantic_model_path / "definition" / "tables"
        tmdl_files = list(tables_folder.glob("*.tmdl"))
        if not tmdl_files:
            logger.error("No .tmdl files found under definition/tables")
            return False

        any_updated = False
        translation_count = 0

        for tmdl_file in tmdl_files:
            try:
                with open(tmdl_file, 'r', encoding='utf-8') as f:
                    content = f.read()

                original_content = content
                
                # First, handle SELECTCOLUMNS expressions
                content, selectcolumns_translations = self.translate_selectcolumns_expression(content)
                file_translation_count = selectcolumns_translations
                
                lines = content.split('\n')
                updated_lines = []
                in_measure_expression = False
                measure_indent_level = 0

                for i, line in enumerate(lines):
                    updated_line = line
                    
                    # CRITICAL: Skip if this is a source reference line OR we're in an M query section
                    if self.is_source_reference_line(line) or self.is_m_query_section(lines, i):
                        updated_lines.append(updated_line)
                        continue

                    # CRITICAL: Always preserve sourceColumn references
                    if 'sourceColumn:' in line.lower():
                        updated_lines.append(updated_line)
                        continue

                    # Detect if we're entering or leaving a measure expression
                    stripped_line = line.strip()
                    if stripped_line.startswith('measure '):
                        in_measure_expression = True
                        measure_indent_level = len(line) - len(line.lstrip())
                    elif in_measure_expression and line.strip() and len(line) - len(line.lstrip()) <= measure_indent_level:
                        if not stripped_line.startswith(('expression:', 'displayFolder:', 'formatString:')):
                            in_measure_expression = False

                    # Enhanced measure expression translation
                    if in_measure_expression and stripped_line.startswith('expression:'):
                        # This is a DAX expression line - translate all column references
                        for old_name, new_name in self.translation_map.items():
                            # Multiple patterns for DAX column references
                            dax_patterns = [
                                # Table[Column] pattern
                                (rf'([A-Za-z0-9_\']+)\[{re.escape(old_name)}\]', rf'\1[{new_name}]'),
                                # Quoted table names
                                (rf"'([^']+)'\[{re.escape(old_name)}\]", rf"'\1'[{new_name}]"),
                                # Function calls with column references
                                (rf'((?:RELATED|MAX|MIN|SUM|AVERAGE|COUNT|VALUE)\s*\(\s*)([A-Za-z0-9_\']+)\[{re.escape(old_name)}\]', rf'\1\2[{new_name}]'),
                                # Direct column references
                                (rf'\[{re.escape(old_name)}\]', rf'[{new_name}]'),
                            ]
                            
                            original_line_content = updated_line
                            for pattern, replacement in dax_patterns:
                                new_line = re.sub(pattern, replacement, updated_line, flags=re.IGNORECASE)
                                if new_line != updated_line:
                                    updated_line = new_line
                                    logger.info(f"[{tmdl_file.name}] Updated DAX in measure: [{old_name}] → [{new_name}]")
                                    file_translation_count += 1
                                    break  # Only apply one pattern per old_name to avoid double translation

                    # Process column definitions (only the column declaration, not sourceColumn)
                    elif line.strip().startswith('column '):
                        for old_name, new_name in self.translation_map.items():
                            # Match column definition line with proper indentation preservation
                            column_pattern = rf'^(\s*)column\s+["\']?{re.escape(old_name)}["\']?(\s*)$'
                            match = re.match(column_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                safe_name = self.safe_column_name(new_name)
                                updated_line = f"{indent}column {safe_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated column: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    # Process name properties within columns (display names only)
                    elif 'name:' in line.lower() and not line.strip().startswith('//'):
                        for old_name, new_name in self.translation_map.items():
                            # Match name property line
                            name_pattern = rf'^(\s*)name:\s*["\']?{re.escape(old_name)}["\']?(\s*)$'
                            match = re.match(name_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                safe_name = self.safe_column_name(new_name)
                                updated_line = f"{indent}name: {safe_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated name property: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    # Enhanced hierarchy processing with mixed language cleanup
                    elif line.strip().startswith('hierarchy '):
                        original_line = line
                        hierarchy_suffix = self.get_hierarchy_suffix(self.target_language)
                        
                        # Extract hierarchy name from the line
                        hierarchy_match = re.search(r"hierarchy\s+'([^']+)'", line)
                        if hierarchy_match:
                            hierarchy_name = hierarchy_match.group(1)
                            translated_name = hierarchy_name
                            
                            # First, clean any mixed language suffixes
                            translated_name = self.clean_mixed_hierarchy_name(translated_name)
                            
                            # Then apply translation mappings
                            translation_applied = False
                            for old_name, new_name in self.translation_map.items():
                                # Check if the hierarchy name contains this term
                                if old_name in translated_name:
                                    translated_name = translated_name.replace(old_name, new_name)
                                    translation_applied = True
                            
                            # Ensure the hierarchy has the correct target language suffix
                            if not translated_name.endswith(hierarchy_suffix):
                                # Remove any trailing hierarchy suffixes and add the correct one
                                for suffix in self.hierarchy_suffixes.values():
                                    if translated_name.endswith(suffix) and suffix != hierarchy_suffix:
                                        translated_name = translated_name.replace(suffix, hierarchy_suffix)
                                        break
                                else:
                                    # No suffix found, add the target suffix
                                    if not translated_name.endswith('_'):
                                        translated_name += '_'
                                    translated_name += hierarchy_suffix
                            
                            if translated_name != hierarchy_name:
                                updated_line = line.replace(f"'{hierarchy_name}'", f"'{translated_name}'")
                                logger.info(f"[{tmdl_file.name}] Translated hierarchy: {hierarchy_name} → {translated_name}")
                                file_translation_count += 1

                    # Process level definitions within hierarchies  
                    elif line.strip().startswith('level '):
                        for old_name, new_name in self.translation_map.items():
                            # Match level definition line
                            level_pattern = rf'^(\s*)level\s+{re.escape(old_name)}(\s*)$'
                            match = re.match(level_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                updated_line = f"{indent}level {new_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated level: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    # Process column references within level definitions (NOT sourceColumn)
                    elif 'column:' in line.lower() and 'sourceColumn:' not in line.lower() and not line.strip().startswith('//'):
                        for old_name, new_name in self.translation_map.items():
                            # Match column: property in hierarchy levels
                            column_ref_pattern = rf'^(\s*)column:\s*{re.escape(old_name)}(\s*)$'
                            match = re.match(column_ref_pattern, line, re.IGNORECASE)
                            
                            if match:
                                indent = match.group(1)
                                trailing = match.group(2) if match.group(2) else ''
                                updated_line = f"{indent}column: {new_name}{trailing}"
                                logger.info(f"[{tmdl_file.name}] Translated column reference: {old_name} → {new_name}")
                                file_translation_count += 1
                                break

                    updated_lines.append(updated_line)

                # Join lines back and handle remaining DAX references in calculated columns
                content = '\n'.join(updated_lines)
                lines = content.split('\n')

                # Final pass: Update any remaining DAX references in calculated columns (NOT in M queries)
                for i, line in enumerate(lines):
                    if (not self.is_source_reference_line(line) and 
                        not self.is_m_query_section(lines, i) and 
                        not in_measure_expression):  # Already handled measure expressions above
                        
                        original_line = line
                        for old_name, new_name in self.translation_map.items():
                            # Match [ColumnName] references in DAX
                            dax_pattern = rf'\[{re.escape(old_name)}\]'
                            if re.search(dax_pattern, line, re.IGNORECASE):
                                line = re.sub(dax_pattern, f'[{new_name}]', line, flags=re.IGNORECASE)
                                if line != original_line:
                                    logger.info(f"[{tmdl_file.name}] Updated DAX reference: [{old_name}] → [{new_name}]")
                                    file_translation_count += 1
                        lines[i] = line

                content = '\n'.join(lines)

                if content != original_content:
                    with open(tmdl_file, 'w', encoding='utf-8') as f:
                        f.write(content)
                    any_updated = True
                    translation_count += file_translation_count
                    logger.info(f"Updated {tmdl_file.name} with {file_translation_count} translations")

            except Exception as e:
                logger.error(f"Error updating {tmdl_file}: {e}")

        logger.info(f"Total translations applied: {translation_count}")
        return any_updated

    def update_all_measures(self):
        """Enhanced update of measure references with comprehensive DAX column reference translation"""
        logger.info("Updating measure references with comprehensive translations...")

        definition_folder = self.semantic_model_path / "definition"
        updated_files = 0
        translation_count = 0

        # Update all .tmdl files in the definition folder (measures, relationships, etc.)
        for tmdl_file in definition_folder.rglob("*.tmdl"):
            # Skip table files as they're handled separately
            if tmdl_file.parent.name == 'tables':
                continue
                
            try:
                with open(tmdl_file, 'r', encoding='utf-8') as f:
                    content = f.read()

                original_content = content
                file_translation_count = 0

                # Enhanced DAX column reference translation
                for old_name, new_name in self.translation_map.items():
                    # Pattern 1: Table[Column] references in DAX (most common)
                    patterns_to_check = [
                        # Standard table column references
                        (rf'([A-Za-z0-9_\']+)\[{re.escape(old_name)}\]', rf'\1[{new_name}]'),
                        # Quoted table names with column references
                        (rf"'([^']+)'\[{re.escape(old_name)}\]", rf"'\1'[{new_name}]"),
                        # RELATED function calls
                        (rf'(RELATED\s*\(\s*)([A-Za-z0-9_\']+)\[{re.escape(old_name)}\](\s*\))', rf'\1\2[{new_name}]\3'),
                        # CALCULATE and FILTER function column references
                        (rf'(FILTER\s*\(\s*)([A-Za-z0-9_\']+)\s*,\s*([A-Za-z0-9_\']+)\[{re.escape(old_name)}\]', rf'\1\2, \3[{new_name}]'),
                        (rf'(CALCULATE\s*\(\s*[^,]+,\s*)([A-Za-z0-9_\']+)\[{re.escape(old_name)}\]', rf'\1\2[{new_name}]'),
                        # MAX, MIN, SUM functions with column references
                        (rf'((?:MAX|MIN|SUM|AVERAGE|COUNT)\s*\(\s*)([A-Za-z0-9_\']+)\[{re.escape(old_name)}\](\s*\))', rf'\1\2[{new_name}]\3'),
                        # VALUE function with column references
                        (rf'(VALUE\s*\(\s*)([A-Za-z0-9_\']+)\[{re.escape(old_name)}\](\s*\))', rf'\1\2[{new_name}]\3'),
                        # Direct column references without table prefix
                        (rf'\[{re.escape(old_name)}\]', rf'[{new_name}]'),
                    ]

                    for pattern, replacement in patterns_to_check:
                        # Find all matches and replace them
                        matches = list(re.finditer(pattern, content, re.IGNORECASE | re.MULTILINE))
                        for match in reversed(matches):  # Reverse to maintain positions
                            # Apply the replacement
                            new_text = re.sub(pattern, replacement, match.group(0), flags=re.IGNORECASE)
                            if new_text != match.group(0):
                                content = content[:match.start()] + new_text + content[match.end():]
                                logger.info(f"Updated DAX reference in {tmdl_file.name}: {match.group(0)} → {new_text}")
                                file_translation_count += 1

                # Enhanced relationship column translation
                lines = content.split('\n')
                for i, line in enumerate(lines):
                    if line.strip().startswith('fromColumn:') or line.strip().startswith('toColumn:'):
                        original_line = line
                        for old_name, new_name in self.translation_map.items():
                            # Match column references at end of line, optionally quoted
                            pattern = rf'(\.)((?:"|\')?){re.escape(old_name)}((?:"|\')?)\s*$'
                            if re.search(pattern, line, re.IGNORECASE):
                                safe_name = self.safe_column_name(new_name)
                                replacement = rf'\1{safe_name}'
                                lines[i] = re.sub(pattern, replacement, line, flags=re.IGNORECASE)
                                if lines[i] != original_line:
                                    logger.info(f"Updated relationship column in {tmdl_file.name}: {original_line.strip()} → {lines[i].strip()}")
                                    file_translation_count += 1
                                    break

                content = '\n'.join(lines)

                if content != original_content:
                    with open(tmdl_file, 'w', encoding='utf-8') as f:
                        f.write(content)
                    updated_files += 1
                    translation_count += file_translation_count
                    if file_translation_count > 0:
                        logger.info(f"Updated references in {tmdl_file.name} with {file_translation_count} translations")

            except Exception as e:
                logger.error(f"Error updating {tmdl_file}: {e}")

        logger.info(f"Updated {updated_files} files with {translation_count} measure translations")
        return updated_files > 0

    # Add this new method to the PowerBIColumnTranslator class
    def fix_visual_field_references(self, visual_config):
        """Fix visual field references that may have become invalid after translation"""
        try:
            if isinstance(visual_config, dict):
                for key, value in visual_config.items():
                    # Fix field references in queries and data transformations
                    if key in ['query', 'dataTransformations', 'select', 'prototypeQuery'] and isinstance(value, str):
                        original_value = value
                        
                        # Fix field references in queries
                        for old_name, new_name in self.translation_map.items():
                            # Pattern 1: "Table"."FieldName" -> "Table"."NewFieldName"  
                            pattern1 = rf'"([^"]+)"\."({re.escape(old_name)})"'
                            replacement1 = rf'"\1"."{new_name}"'
                            value = re.sub(pattern1, replacement1, value, flags=re.IGNORECASE)
                            
                            # Pattern 2: 'Table'[FieldName] -> 'Table'[NewFieldName]
                            pattern2 = rf"'([^']+)'\[{re.escape(old_name)}\]"
                            replacement2 = rf"'\1'[{new_name}]"
                            value = re.sub(pattern2, replacement2, value, flags=re.IGNORECASE)
                            
                            # Pattern 3: [FieldName] -> [NewFieldName] (standalone references)
                            pattern3 = rf'\[{re.escape(old_name)}\]'
                            replacement3 = f'[{new_name}]'
                            value = re.sub(pattern3, replacement3, value, flags=re.IGNORECASE)
                            
                            # Pattern 4: FieldName without brackets
                            pattern4 = rf'\b{re.escape(old_name)}\b'
                            replacement4 = new_name
                            value = re.sub(pattern4, replacement4, value, flags=re.IGNORECASE)
                        
                        if value != original_value:
                            visual_config[key] = value
                            logger.info(f"Fixed visual field references in {key}")
                    
                    # Recursively fix nested objects
                    elif isinstance(value, dict):
                        self.fix_visual_field_references(value)
                    elif isinstance(value, list):
                        for item in value:
                            if isinstance(item, dict):
                                self.fix_visual_field_references(item)
                                
        except Exception as e:
            logger.warning(f"Error fixing visual field references: {e}")
        
        return visual_config

    # Complete updated update_report_json function
    def update_report_json(self):
        """Update report.json file with enhanced translation including deep filter processing and visual field fixes"""
        logger.info("Updating report JSON files with enhanced translations...")

        if not self.report_path:
            logger.warning("No report path found, skipping report update")
            return False

        # Find report JSON files
        json_files = list(self.report_path.glob("*.json"))
        if not json_files:
            logger.warning("No JSON files found in report folder")
            return False

        updated_files = 0
        translation_count = 0

        for json_file in json_files:
            try:
                with open(json_file, 'r', encoding='utf-8') as f:
                    content = f.read()

                original_content = content
                
                # First pass: Load as JSON and process structured content
                try:
                    report_obj = json.load(open(json_file, 'r', encoding='utf-8'))
                    file_changes = 0

                    def walk_and_translate(node, path=""):
                        nonlocal file_changes
                        
                        if isinstance(node, dict):
                            for k, v in list(node.items()):
                                current_path = f"{path}.{k}" if path else k
                                
                                # Handle visual config JSON strings
                                if k == 'config' and isinstance(v, str) and v.strip():
                                    try:
                                        config_obj = json.loads(v)
                                        original_config = json.dumps(config_obj, sort_keys=True)
                                        
                                        # First translate within the config
                                        walk_and_translate(config_obj, f"{current_path}_parsed")
                                        
                                        # Then fix visual field references
                                        config_obj = self.fix_visual_field_references(config_obj)
                                        
                                        new_config = json.dumps(config_obj, sort_keys=True)
                                        if new_config != original_config:
                                            node[k] = json.dumps(config_obj, ensure_ascii=False, separators=(',', ':'))
                                            file_changes += 1
                                            logger.info(f"Updated visual config at {current_path}")
                                            
                                    except json.JSONDecodeError:
                                        pass  # Skip malformed JSON
                                        
                                # Handle filters with enhanced translation
                                elif k == 'filters':
                                    if self.update_visual_filters_enhanced(node):
                                        file_changes += 1
                                        
                                # Handle prototypeQuery and other query-like fields
                                elif k in ['prototypeQuery', 'query', 'select'] and isinstance(v, dict):
                                    original_query = json.dumps(v, sort_keys=True)
                                    self.fix_visual_field_references(v)
                                    walk_and_translate(v, current_path)
                                    new_query = json.dumps(v, sort_keys=True)
                                    if new_query != original_query:
                                        file_changes += 1
                                        logger.info(f"Updated query references at {current_path}")
                                        
                                # Handle regular string values
                                elif isinstance(v, str) and k != 'NativeReferenceName':
                                    original_v = v
                                    
                                    # Handle quoted strings like 'Title text'
                                    if v.startswith("'") and v.endswith("'") and len(v) > 2:
                                        inner_text = v[1:-1]
                                        translated_inner = inner_text
                                        
                                        for old_name, new_name in self.translation_map.items():
                                            translated_inner = re.sub(
                                                rf'\b{re.escape(old_name)}\b', 
                                                new_name, 
                                                translated_inner, 
                                                flags=re.IGNORECASE
                                            )
                                        
                                        if translated_inner != inner_text:
                                            node[k] = f"'{translated_inner}'"
                                            file_changes += 1
                                    
                                    else:
                                        # Regular string translation
                                        translated_v = v
                                        hierarchy_suffix = self.get_hierarchy_suffix(self.target_language)
                                        
                                        for old_name, new_name in self.translation_map.items():
                                            # Direct replacement
                                            if translated_v == old_name:
                                                translated_v = new_name
                                                break
                                            
                                            if any(suffix in translated_v for suffix in self.hierarchy_suffixes.values()):
                                                # Clean mixed hierarchy name first
                                                translated_v = self.clean_mixed_hierarchy_name(translated_v)
                                                
                                                # Then apply term translations
                                                if old_name in translated_v:
                                                    translated_v = translated_v.replace(old_name, new_name)

                                            # Pattern-based replacement for complex strings
                                            patterns = [
                                                (rf'\b{re.escape(old_name)}\b', new_name),
                                                (rf'(?<=\.){re.escape(old_name)}(?=[\."\'\\]|$)', new_name),
                                                (rf'"{re.escape(old_name)}"', f'"{new_name}"')
                                            ]
                                            
                                            for pattern, replacement in patterns:
                                                new_translated = re.sub(pattern, replacement, translated_v, flags=re.IGNORECASE)
                                                if new_translated != translated_v:
                                                    translated_v = new_translated
                                                    break
                                        
                                        if translated_v != v:
                                            node[k] = translated_v
                                            file_changes += 1
                                
                                else:
                                    # Recursively process nested structures
                                    walk_and_translate(v, current_path)
                                    
                        elif isinstance(node, list):
                            for i, item in enumerate(node):
                                walk_and_translate(item, f"{path}[{i}]")

                    walk_and_translate(report_obj)

                    if file_changes > 0:
                        # Write the updated JSON
                        with open(json_file, 'w', encoding='utf-8') as f:
                            json.dump(report_obj, f, ensure_ascii=False, indent=2)
                        
                        updated_files += 1
                        translation_count += file_changes
                        logger.info(f"Updated {json_file.name} with {file_changes} translations")

                except json.JSONDecodeError as e:
                    logger.error(f"Could not parse JSON file {json_file}: {e}")
                    continue

            except Exception as e:
                logger.error(f"Error updating {json_file}: {e}")

        logger.info(f"Updated {updated_files} JSON files with {translation_count} translations")
        return updated_files > 0

    def validate_changes(self):
        """Enhanced validation that checks translations were applied correctly"""
        logger.info("Validating translation changes...")

        tables_folder = self.semantic_model_path / "definition" / "tables"
        tmdl_files = list(tables_folder.glob("*.tmdl"))
        
        if not tmdl_files:
            return False

        validation_results = {
            'source_references_preserved': False,
            'translations_applied': False,
            'filters_translated': False,
            'json_structure_valid': False,
            'files_checked': 0
        }

        try:
            # Check TMDL files
            for tmdl_file in tmdl_files[:3]:  # Check first 3 files for validation
                with open(tmdl_file, 'r', encoding='utf-8') as f:
                    content = f.read()
                
                validation_results['files_checked'] += 1

                # Check that source references still exist in partition sections
                if any(indicator in content for indicator in ['Source =', 'Excel.Workbook', 'Promoted Headers', 'sourceColumn:']):
                    validation_results['source_references_preserved'] = True

                # Check that at least one translation was applied
                for old_name, new_name in list(self.translation_map.items())[:5]:  # Check first 5 translations
                    if f'column {new_name}' in content or f'name: {new_name}' in content:
                        validation_results['translations_applied'] = True
                        break

            # Check JSON files for filter translations and structure
            if self.report_path:
                json_files = list(self.report_path.glob("*.json"))
                for json_file in json_files[:2]:  # Check first 2 JSON files
                    try:
                        with open(json_file, 'r', encoding='utf-8') as f:
                            report_obj = json.load(f)
                        
                        validation_results['json_structure_valid'] = True
                        
                        # Look for translated names in the JSON structure
                        json_content = json.dumps(report_obj, ensure_ascii=False)
                        for old_name, new_name in list(self.translation_map.items())[:3]:
                            if new_name in json_content:
                                validation_results['filters_translated'] = True
                                break
                                
                    except json.JSONDecodeError:
                        logger.warning(f"JSON structure validation failed for {json_file}")
                        continue
                    except Exception:
                        continue

            logger.info(f"Validation results: {validation_results}")
            return all(validation_results.values())

        except Exception as e:
            logger.error(f"Error validating changes: {e}")
            return False

    def run(self):
        """Main execution method with enhanced error handling"""
        try:
            # Get inputs
            self.get_user_inputs()

            # Show sample translations
            print("\nSample translations that will be applied:")
            for i, (old_name, new_name) in enumerate(list(self.translation_map.items())[:5]):
                print(f"  {old_name} → {new_name}")
            if len(self.translation_map) > 5:
                print(f"  ... and {len(self.translation_map) - 5} more translations")

            # Confirm operation
            print("\n" + "=" * 60)
            print("This operation will:")
            print(f"1. Apply {len(self.translation_map)} column name translations")
            print(f"2. Update DAX references to use new translated names")
            print(f"3. PRESERVE source column references in M queries")
            print(f"4. Update visual references with enhanced filter support")
            print(f"5. Deep translate FILTER expressions with proper unicode handling")
            print()
            confirm = input(f"Proceed with translation? (y/n): ").strip().lower()
            if confirm != 'y':
                print("Operation cancelled.")
                return

            # Create backup
            print("\nCreating backup...")
            backup_path = self.create_backup()
            if not backup_path:
                proceed = input("Backup failed. Continue anyway? (y/n): ").strip().lower()
                if proceed != 'y':
                    print("Operation cancelled.")
                    return

            # Perform updates
            print("\nStarting column translation operations...")

            results = {}
            results['tmdl_updated'] = self.update_tmdl_files()
            results['measures_updated'] = self.update_all_measures()
            results['report_updated'] = self.update_report_json()

            # Validate changes
            validation_passed = self.validate_changes()

            # Show results
            print("\n" + "=" * 60)
            print("TRANSLATION RESULTS")
            print("=" * 60)

            success_count = sum(results.values())
            if success_count > 0:
                print("Column translation completed successfully!")
                print(f"Updated {success_count} components:")

                if results['tmdl_updated']:
                    print("  ✓ Table definitions (.tmdl) - display names translated")
                if results['measures_updated']:
                    print("  ✓ Measure references - DAX translated")
                if results['report_updated']:
                    print("  ✓ Report visuals (JSON) - display references translated")

                if validation_passed:
                    print("  ✓ Source references preserved")
                else:
                    print("  ⚠ Warning: Could not fully validate translation")

                if self.backup_created:
                    print(f"\nBackup created at: {backup_path}")

                print("\nNext steps:")
                print("1. Open Power BI Desktop")
                print("2. Open your .pbip file")
                print("3. Refresh your data (should work without errors)")
                print("4. Verify visuals show the translated column names")
                print("\nKey points:")
                print("• Source still references original English column names")
                print("• Power BI displays the translated names from your JSON")
                print("• DAX formulas use the translated display names")
                print("• No changes needed to your Excel/CSV files")

            else:
                print("No updates were made. Please check:")
                print("- PBIP path is correct")
                print("- Translation JSON file is valid")
                print("- Column names in JSON match your Power BI model")
                print("- File permissions allow modifications")

        except KeyboardInterrupt:
            print("\nOperation cancelled by user.")
        except Exception as e:
            logger.error(f"Error during operation: {e}")
            print(f"\nError: {e}")
            print("Please check the error log and try again.")

def main():
    """Entry point"""
    translator = PowerBIColumnTranslator()
    translator.run()

if __name__ == "__main__":
    main()