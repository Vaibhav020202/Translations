import os
import yaml
import json
import re
from pathlib import Path
from typing import Dict, List, Any, Optional, Callable, Tuple
import logging
from dataclasses import dataclass, field

# Configure logging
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

@dataclass
class ReportFile:
    """Represents a report.json file with its content"""
    file_path: Path
    content: Dict[str, Any]
    is_modified: bool = False

class EnhancedPBIPTranslationEditor:
    """Enhanced class for handling PBIP TMDL file operations with multi-language translation support"""
    
    def __init__(self, pbip_root_path: str):
        """
        Initialize the Enhanced PBIP Translation Editor
        
        Args:
            pbip_root_path (str): Path to the root PBIP project directory
        """
        self.pbip_root = Path(pbip_root_path)
        self.semantic_model_path = None
        self.definition_path = None
        self.tables_path = None
        self.report_path = None
        self.report_json_path = None
        self.diagram_layout_path = None
        self.model_tmdl_path = None
        self.relationships_path = None
        
        self.tmdl_files: List[TMDLFile] = []
        self.report_file: Optional[ReportFile] = None
        self.backup_dir = self.pbip_root / "backups"
        
        # Enhanced multi-language support
        self.all_translation_maps: Dict[str, Dict[str, str]] = {}
        self.supported_languages: List[str] = []
        self.translation_mapping: Dict[str, str] = {}
        self.source_language: str = ""
        self.target_language: str = ""
        self.applied_translations: List[Tuple[str, str]] = []
        self.language_detection_confidence: float = 0.0
        self.translation_folder_path: str = ""
        
        self._discover_structure()
        self._validate_structure()
        self._load_report_json()
    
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
    
    def _load_report_json(self):
        """Load the report.json file"""
        if self.report_json_path and self.report_json_path.exists():
            try:
                with open(self.report_json_path, 'r', encoding='utf-8') as f:
                    content = json.load(f)
                
                self.report_file = ReportFile(
                    file_path=self.report_json_path,
                    content=content
                )
                logger.info("Report.json loaded successfully")
            except Exception as e:
                logger.error(f"Error loading report.json: {e}")
                self.report_file = None
        else:
            logger.warning("report.json not found")
            self.report_file = None
    
    def _clean_translation_files(self, translation_folder_path: str):
        """
        Clean all JSON translation files by removing single quotes from values
        
        Args:
            translation_folder_path (str): Path to folder containing translation JSON files
        """
        logger.info("Cleaning single quotes from translation files...")
        folder_path = Path(translation_folder_path)
        json_files = list(folder_path.glob("*.json"))
        
        files_modified = 0
        total_quotes_removed = 0
        
        for json_file in json_files:
            try:
                # Load the JSON file
                with open(json_file, 'r', encoding='utf-8') as f:
                    original_content = f.read()
                    translation_data = json.loads(original_content)
                
                # Clean the translation data
                cleaned_data = {}
                quotes_removed_in_file = 0
                
                for key, value in translation_data.items():
                    # Remove single quotes from both key and value
                    cleaned_key = key.replace("'", "") if isinstance(key, str) else key
                    cleaned_value = value.replace("'", "") if isinstance(value, str) else value
                    
                    if cleaned_key != key:
                        quotes_removed_in_file += 1
                        logger.debug(f"Cleaned key: '{key}' -> '{cleaned_key}'")
                    
                    if cleaned_value != value:
                        quotes_removed_in_file += 1
                        logger.debug(f"Cleaned value: '{value}' -> '{cleaned_value}'")
                    
                    cleaned_data[cleaned_key] = cleaned_value
                
                # Save the cleaned file if changes were made
                if quotes_removed_in_file > 0:
                    with open(json_file, 'w', encoding='utf-8') as f:
                        json.dump(cleaned_data, f, indent=2, ensure_ascii=False)
                    
                    files_modified += 1
                    total_quotes_removed += quotes_removed_in_file
                    logger.info(f"Cleaned {quotes_removed_in_file} single quotes from {json_file.name}")
                
            except Exception as e:
                logger.error(f"Error cleaning {json_file}: {e}")
                continue
        
        logger.info(f"Translation file cleaning complete:")
        logger.info(f"  Files processed: {len(json_files)}")
        logger.info(f"  Files modified: {files_modified}")
        logger.info(f"  Total quotes removed: {total_quotes_removed}")
    
    def load_translation_folder(self, translation_folder_path: str) -> bool:
        """
        Load multiple translation files from a folder and create reverse mappings
        First cleans single quotes from all JSON files
        
        Args:
            translation_folder_path (str): Path to folder containing translation JSON files
            
        Returns:
            bool: True if loaded successfully, False otherwise
        """
        try:
            folder_path = Path(translation_folder_path)
            if not folder_path.exists():
                raise FileNotFoundError(f"Translation folder not found: {translation_folder_path}")
            
            # Step 1: Clean all JSON files by removing single quotes
            self._clean_translation_files(translation_folder_path)
            
            # Step 2: Load the cleaned translation files
            json_files = list(folder_path.glob("*.json"))
            if not json_files:
                raise FileNotFoundError(f"No JSON translation files found in: {translation_folder_path}")
            
            self.all_translation_maps = {}
            detected_languages = set(['english'])  # English is always the base language
            
            # Load each translation file
            for json_file in json_files:
                try:
                    with open(json_file, 'r', encoding='utf-8') as f:
                        translation_data = json.load(f)
                    
                    # Parse filename to determine languages (e.g., en_hn.json -> english to hindi)
                    filename = json_file.stem.lower()
                    if '_' in filename:
                        parts = filename.split('_')
                        if len(parts) >= 2:
                            source_code = parts[0]
                            target_code = parts[1]
                            
                            # Map language codes
                            lang_mapping = {
                                'en': 'english', 'eng': 'english',
                                'hn': 'hindi', 'hi': 'hindi',
                                'fr': 'french', 'fra': 'french',
                                'es': 'spanish', 'spa': 'spanish',
                                'de': 'german', 'deu': 'german'
                            }
                            
                            source_lang = lang_mapping.get(source_code, source_code)
                            target_lang = lang_mapping.get(target_code, target_code)
                            
                            # Store the mapping
                            map_key = f"{source_lang}_to_{target_lang}"
                            self.all_translation_maps[map_key] = translation_data
                            detected_languages.add(source_lang)
                            detected_languages.add(target_lang)
                            
                            logger.info(f"Loaded translation: {source_lang} -> {target_lang} ({len(translation_data)} entries)")
                    
                except Exception as e:
                    logger.warning(f"Could not load translation file {json_file}: {e}")
                    continue
            
            self.supported_languages = sorted(list(detected_languages))
            self.translation_folder_path = translation_folder_path
            
            # Create reverse mappings
            self._create_reverse_mappings()
            
            logger.info(f"Total translation mappings loaded: {len(self.all_translation_maps)}")
            logger.info(f"Supported languages: {', '.join(self.supported_languages)}")
            return True
            
        except Exception as e:
            logger.error(f"Error loading translation folder: {e}")
            return False
    
    def _create_reverse_mappings(self):
        """Create reverse mappings for all translation files"""
        reverse_maps = {}
        
        for map_key, translation_data in list(self.all_translation_maps.items()):
            # Create reverse mapping (e.g., english_to_hindi -> hindi_to_english)
            parts = map_key.split('_to_')
            if len(parts) == 2:
                source_lang, target_lang = parts
                reverse_key = f"{target_lang}_to_{source_lang}"
                
                # Only create if not already exists
                if reverse_key not in self.all_translation_maps:
                    reverse_maps[reverse_key] = {v: k for k, v in translation_data.items()}
                    logger.info(f"Created reverse mapping: {target_lang} -> {source_lang}")
        
        self.all_translation_maps.update(reverse_maps)
    
    def _detect_current_language(self) -> str:
        """
        Auto-detect current language based on measure names
        
        Returns:
            str: Detected language
        """
        if not self.all_translation_maps:
            logger.warning("No translation mappings loaded")
            return 'english'  # Default fallback
        
        all_measures = self.list_all_measures()
        flat_measures = [measure for measures in all_measures.values() for measure in measures]
        
        if not flat_measures:
            logger.warning("No measures found in model")
            return 'english'
        
        language_scores = {}
        
        # Check each language for matches
        for lang in self.supported_languages:
            score = 0
            total_checked = 0
            
            # Check direct mappings from this language to English
            for map_key, translations in self.all_translation_maps.items():
                if map_key.startswith(f"{lang}_to_"):
                    for source_term in translations.keys():
                        if source_term in flat_measures:
                            score += 1
                        total_checked += 1
            
            # Calculate confidence percentage
            if total_checked > 0:
                confidence = (score / total_checked) * 100
                language_scores[lang] = {'score': score, 'confidence': confidence}
        
        if not language_scores:
            logger.warning("Could not detect language from measures")
            return 'english'
        
        # Find language with highest score
        best_match = max(language_scores.items(), key=lambda x: x[1]['score'])
        detected_lang = best_match[0]
        self.language_detection_confidence = best_match[1]['confidence']
        
        logger.info(f"Language detection results:")
        for lang, data in language_scores.items():
            logger.info(f"  {lang}: {data['score']} matches ({data['confidence']:.1f}% confidence)")
        
        return detected_lang
    
    def _build_translation_chain(self, source_lang: str, target_lang: str) -> dict:
        """
        Build translation mapping chain from source to target language
        
        Args:
            source_lang (str): Source language
            target_lang (str): Target language
            
        Returns:
            dict: Translation mapping
        """
        if source_lang == target_lang:
            logger.warning("Source and target languages are the same")
            return {}
        
        logger.info(f"Building translation chain: {source_lang} -> {target_lang}")
        
        translation_mapping = {}
        
        # Direct mapping
        direct_key = f"{source_lang}_to_{target_lang}"
        if direct_key in self.all_translation_maps:
            logger.info(f"Using direct mapping: {direct_key}")
            translation_mapping = self.all_translation_maps[direct_key].copy()
        else:
            # Chain through English: source -> english -> target
            source_to_eng_key = f"{source_lang}_to_english"
            eng_to_target_key = f"english_to_{target_lang}"
            
            if (source_to_eng_key in self.all_translation_maps and 
                eng_to_target_key in self.all_translation_maps):
                
                logger.info(f"Chaining through English: {source_lang} -> english -> {target_lang}")
                
                source_to_eng = self.all_translation_maps[source_to_eng_key]
                eng_to_target = self.all_translation_maps[eng_to_target_key]
                
                # Build chained mapping
                successful_chains = 0
                
                for source_term, english_term in source_to_eng.items():
                    if english_term in eng_to_target:
                        translation_mapping[source_term] = eng_to_target[english_term]
                        successful_chains += 1
                
                logger.info(f"Successfully chained {successful_chains} terms through English")
            else:
                logger.error(f"No translation path found for {source_lang} -> {target_lang}")
                return {}
        
        return translation_mapping
    
    def discover_tmdl_files(self) -> List[TMDLFile]:
        """
        Discover all .tmdl files in the tables directory
        
        Returns:
            List[TMDLFile]: List of discovered TMDL files
        """
        self.tmdl_files.clear()
        
        if not self.tables_path or not self.tables_path.exists():
            logger.error("Tables path not found")
            return []
        
        for tmdl_file in self.tables_path.glob("*.tmdl"):
            table_name = tmdl_file.stem
            
            try:
                with open(tmdl_file, 'r', encoding='utf-8') as f:
                    content = f.read()
                
                tmdl_obj = TMDLFile(
                    file_path=tmdl_file,
                    table_name=table_name,
                    content=content
                )
                
                tmdl_obj.parsed_data = self._parse_tmdl_content(content)
                self.tmdl_files.append(tmdl_obj)
                
                logger.info(f"Discovered TMDL file: {table_name}")
                
            except Exception as e:
                logger.error(f"Error reading {tmdl_file}: {e}")
        
        logger.info(f"Total TMDL files discovered: {len(self.tmdl_files)}")
        return self.tmdl_files
    
    def _parse_tmdl_content(self, content: str) -> Dict[str, Any]:
        """Parse TMDL content to extract structured information"""
        parsed_data = {
            'tables': [],
            'measures': [],
            'columns': [],
            'relationships': [],
            'annotations': [],
            'raw_sections': {}
        }
        
        try:
            sections = self._split_tmdl_sections(content)
            parsed_data['raw_sections'] = sections
            parsed_data['tables'] = self._extract_tables(content)
            parsed_data['measures'] = self._extract_measures(content)
            parsed_data['columns'] = self._extract_columns(content)
            parsed_data['relationships'] = self._extract_relationships(content)
            parsed_data['annotations'] = self._extract_annotations(content)
        except Exception as e:
            logger.warning(f"Error parsing TMDL content: {e}")
        
        return parsed_data
    
    def _split_tmdl_sections(self, content: str) -> Dict[str, str]:
        """Split TMDL content into logical sections"""
        sections = {}
        current_section = None
        current_content = []
        
        for line in content.split('\n'):
            if line.strip().startswith('table ') or line.strip().startswith('measure '):
                if current_section:
                    sections[current_section] = '\n'.join(current_content)
                current_section = line.strip()
                current_content = [line]
            else:
                if current_section:
                    current_content.append(line)
                else:
                    if 'header' not in sections:
                        sections['header'] = ''
                    sections['header'] += line + '\n'
        
        if current_section and current_content:
            sections[current_section] = '\n'.join(current_content)
        
        return sections
    
    def _extract_tables(self, content: str) -> List[Dict[str, Any]]:
        """Extract table definitions from TMDL content"""
        tables = []
        table_pattern = r'table\s+([\'"]?)(\w+)\1\s*\{'
        
        for match in re.finditer(table_pattern, content):
            table_name = match.group(2)
            tables.append({'name': table_name, 'definition_start': match.start()})
        
        return tables
    
    def _extract_measures(self, content: str) -> List[Dict[str, Any]]:
        """Extract measure definitions with improved pattern matching"""
        measures = []
        
        # More comprehensive pattern to capture various measure formats
        measure_patterns = [
            # Pattern 1: measure 'Name' = or measure Name =
            r"measure\s+(?:['\"]([^'\"]+)['\"]|([^\s=]+))\s*=\s*(.*?)(?=\s*(?:measure\s|column\s|table\s|\}|$))",
            # Pattern 2: Direct measure definitions
            r"^\s*(['\"]?[^'\"=\n]+['\"]?)\s*=\s*(.*?)(?=\s*^\s*['\"]?[^'\"=\n]+['\"]?\s*=|\Z)",
        ]
        
        for pattern in measure_patterns:
            for match in re.finditer(pattern, content, re.DOTALL | re.MULTILINE):
                groups = match.groups()
                # Get the first non-None group as measure name
                measure_name = None
                for group in groups[:2]:  # First two groups are potential names
                    if group:
                        measure_name = group.strip().strip("'\"")
                        break
                
                if measure_name:
                    dax_expression = groups[-1].strip() if len(groups) > 0 else ""
                    # Clean up DAX expression
                    dax_expression = re.sub(r'\s+', ' ', dax_expression)
                    dax_expression = re.sub(r'`{3,}', '', dax_expression).strip()
                    
                    measures.append({
                        'name': measure_name,
                        'dax': dax_expression,
                        'position': match.start(),
                        'full_match': match.group(0)
                    })
                    logger.debug(f"Found measure: '{measure_name}'")
        
        # Remove duplicates based on name
        unique_measures = {}
        for measure in measures:
            if measure['name'] not in unique_measures:
                unique_measures[measure['name']] = measure
        
        return list(unique_measures.values())
    
    def _extract_columns(self, content: str) -> List[Dict[str, Any]]:
        """Extract column definitions from TMDL content"""
        columns = []
        column_pattern = r'column\s+([\'"]?)(\w+)\1'
        
        for match in re.finditer(column_pattern, content):
            column_name = match.group(2)
            columns.append({'name': column_name, 'position': match.start()})
        
        return columns
    
    def _extract_relationships(self, content: str) -> List[Dict[str, Any]]:
        """Extract relationship definitions from TMDL content"""
        relationships = []
        relationship_pattern = r'relationship\s+.*?(?=\n\s*(?:relationship|table|measure|\}|\Z))'
        
        for match in re.finditer(relationship_pattern, content, re.DOTALL):
            relationships.append({
                'definition': match.group(0).strip(),
                'position': match.start()
            })
        
        return relationships
    
    def _extract_annotations(self, content: str) -> List[Dict[str, Any]]:
        """Extract annotation definitions from TMDL content"""
        annotations = []
        annotation_pattern = r'annotation\s+([\'"]?)(\w+)\1\s*=\s*([\'"]?)(.*?)\3'
        
        for match in re.finditer(annotation_pattern, content):
            annotations.append({
                'name': match.group(2),
                'value': match.group(4),
                'position': match.start()
            })
        
        return annotations
    
    def _safe_quote_name(self, name: str) -> str:
        """
        Safely quote measure names that contain special characters
        
        Args:
            name (str): The name to potentially quote
            
        Returns:
            str: Properly quoted name if needed
        """
        # Characters that require quoting in TMDL
        special_chars = r"[\s\-\u0900-\u097F\u4e00-\u9fff'\".,;:!@#$%^&*()+=\[\]{}|\\/<>?]"
        
        if re.search(special_chars, name):
            # Escape existing single quotes and wrap in single quotes
            escaped_name = name.replace("'", "''")
            return f"'{escaped_name}'"
        
        return name
    
    def translate_measures_in_tmdl(self, tmdl_file: TMDLFile) -> int:
        """
        Translate measure names in TMDL file with improved pattern matching
        """
        if not self.translation_mapping:
            logger.warning("No translation mapping available")
            return 0
        
        original_content = tmdl_file.content
        content = original_content
        translations_applied = 0
        
        measures = tmdl_file.parsed_data.get('measures', [])
        
        logger.info(f"Processing {len(measures)} measures in {tmdl_file.table_name}")
        
        for measure in measures:
            measure_name = measure['name']
            
            # Check if we have a translation
            if measure_name in self.translation_mapping:
                translated_name = self.translation_mapping[measure_name]
                safe_translated_name = self._safe_quote_name(translated_name)
                
                logger.info(f"Translating: '{measure_name}' -> '{translated_name}'")
                
                # Translation patterns for measure definitions
                patterns_to_try = [
                    (rf"(measure\s+['\"]){re.escape(measure_name)}(['\"]?\s*=)", 
                     rf"\g<1>{translated_name}\g<2>"),
                    (rf"(measure\s+){re.escape(measure_name)}(\s*=)", 
                     rf"\g<1>{safe_translated_name}\g<2>"),
                ]
                
                translation_applied = False
                for pattern, replacement in patterns_to_try:
                    new_content = re.sub(pattern, replacement, content, flags=re.MULTILINE)
                    if new_content != content:
                        content = new_content
                        translations_applied += 1
                        translation_applied = True
                        break
                
                if not translation_applied:
                    logger.warning(f"Could not find pattern to translate '{measure_name}'")
                
                # Update DAX references
                dax_patterns = [
                    (rf'\[{re.escape(measure_name)}\]', f'[{translated_name}]'),
                    (rf'"{re.escape(measure_name)}"', f'"{translated_name}"'),
                    (rf"'{re.escape(measure_name)}'", f"'{translated_name}'"),
                ]
                
                for old_pattern, new_pattern in dax_patterns:
                    if re.search(old_pattern, content):
                        content = re.sub(old_pattern, new_pattern, content)
                        logger.debug(f"Updated DAX reference: {old_pattern} -> {new_pattern}")
                
                # Record the translation
                self.applied_translations.append((measure_name, translated_name))
        
        # Update file if changes were made
        if content != original_content:
            tmdl_file.content = content
            tmdl_file.is_modified = True
            tmdl_file.parsed_data = self._parse_tmdl_content(content)
            logger.info(f"Updated {tmdl_file.table_name} with {translations_applied} translations")
        
        return translations_applied
    
    def translate_all_measures(self) -> Dict[str, int]:
        """
        Apply translations to all TMDL files using the loaded translation mapping
        
        Returns:
            Dict[str, int]: Summary of translations per table
        """
        if not self.translation_mapping:
            logger.error("No translation mapping available. Set languages first.")
            return {}
        
        translation_summary = {}
        self.applied_translations.clear()
        
        for tmdl_file in self.tmdl_files:
            translations_applied = self.translate_measures_in_tmdl(tmdl_file)
            if translations_applied > 0:
                translation_summary[tmdl_file.table_name] = translations_applied
        
        logger.info(f"Translation complete. Total files modified: {len(translation_summary)}")
        return translation_summary
    
    def _update_report_json_translations(self):
        """Update translated measure references in report.json"""
        if not self.report_file or not self.applied_translations:
            logger.warning("No report file or translations to process")
            return
        
        logger.info(f"Starting report.json translation update with {len(self.applied_translations)} translations")
        total_updates = 0
        
        def update_json_recursively(obj, path=""):
            """Recursively update JSON object with translations"""
            nonlocal total_updates
            
            if isinstance(obj, dict):
                for key, value in obj.items():
                    current_path = f"{path}.{key}" if path else key
                    
                    if isinstance(value, str):
                        original_value = value
                        updated_value = self._apply_translation_to_string(value)
                        if updated_value != original_value:
                            obj[key] = updated_value
                            total_updates += 1
                            logger.debug(f"Updated field at {current_path}")
                    
                    elif isinstance(value, (dict, list)):
                        update_json_recursively(value, current_path)
            
            elif isinstance(obj, list):
                for i, item in enumerate(obj):
                    if isinstance(item, (dict, list)):
                        update_json_recursively(item, f"{path}[{i}]")
                    elif isinstance(item, str):
                        original_item = item
                        updated_item = self._apply_translation_to_string(item)
                        if updated_item != original_item:
                            obj[i] = updated_item
                            total_updates += 1
                            logger.debug(f"Updated list item at {path}[{i}]")

        try:
            update_json_recursively(self.report_file.content)
            
            if total_updates > 0:
                self.report_file.is_modified = True
                logger.info(f"Successfully updated {total_updates} measure references in report.json")
            else:
                logger.warning("No measure references found to update in report.json")
                
        except Exception as e:
            logger.error(f"Error updating report.json: {e}")
    
    def _apply_translation_to_string(self, text: str) -> str:
        """Apply translations to any string (including JSON strings)"""
        updated_text = text
        
        for old_name, new_name in self.applied_translations:
            old_escaped = re.escape(old_name)
            
            # Comprehensive patterns for all Power BI references
            patterns = [
                (f'"Property":"{old_name}"', f'"Property":"{new_name}"'),
                (f'"NativeReferenceName":"{old_name}"', f'"NativeReferenceName":"{new_name}"'),
                (f"'{old_name}", f"'{new_name}"),
                (f'"{old_name}', f'"{new_name}'),
                (rf'("{old_escaped}")', f'"{new_name}"'),
                (rf"('{old_escaped}')", f"'{new_name}'"),
            ]
            
            for old_pattern, new_pattern in patterns:
                if old_pattern in updated_text:
                    count_before = updated_text.count(old_pattern)
                    updated_text = updated_text.replace(old_pattern, new_pattern)
                    if count_before > 0:
                        logger.debug(f"Applied translation pattern '{old_pattern}' -> '{new_pattern}' ({count_before} times)")
            
            # Handle visual titles and text with spaces
            title_patterns = [
                (f"'{old_name} by", f"'{new_name} by"),
                (f'"{old_name} by', f'"{new_name} by'),
                (f'{old_name} by', f'{new_name} by'),
            ]
            
            for old_pattern, new_pattern in title_patterns:
                if old_pattern in updated_text:
                    count_before = updated_text.count(old_pattern)
                    updated_text = updated_text.replace(old_pattern, new_pattern)
                    if count_before > 0:
                        logger.debug(f"Applied title pattern '{old_pattern}' -> '{new_pattern}' ({count_before} times)")
        
        return updated_text
    
    def create_backup(self):
        """Create backup of all TMDL files and report.json before modifications"""
        if not self.backup_dir.exists():
            self.backup_dir.mkdir(parents=True)
        
        from datetime import datetime
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_folder = self.backup_dir / f"backup_{timestamp}_{getattr(self, 'source_language', 'unknown')}_to_{getattr(self, 'target_language', 'unknown')}"
        backup_folder.mkdir()
        
        tmdl_backup_count = 0
        for tmdl_file in self.tmdl_files:
            backup_file = backup_folder / tmdl_file.file_path.name
            backup_file.write_text(tmdl_file.content, encoding='utf-8')
            tmdl_backup_count += 1
        
        if self.report_file:
            backup_report = backup_folder / "report.json"
            with open(backup_report, 'w', encoding='utf-8') as f:
                json.dump(self.report_file.content, f, indent=2, ensure_ascii=False)
        
        logger.info(f"Backup created at: {backup_folder}")
        logger.info(f"Backed up {tmdl_backup_count} TMDL files and report.json")
        return backup_folder
    
    def save_changes(self, create_backup: bool = True):
        """Save all modified TMDL files and report.json"""
        if create_backup:
            self.create_backup()
        
        modified_count = 0
        
        for tmdl_file in self.tmdl_files:
            if tmdl_file.is_modified:
                try:
                    with open(tmdl_file.file_path, 'w', encoding='utf-8') as f:
                        f.write(tmdl_file.content)
                    modified_count += 1
                    logger.info(f"Saved changes to TMDL: {tmdl_file.table_name}")
                except Exception as e:
                    logger.error(f"Error saving {tmdl_file.table_name}: {e}")
        
        if self.report_file and self.report_file.is_modified:
            try:
                with open(self.report_file.file_path, 'w', encoding='utf-8') as f:
                    json.dump(self.report_file.content, f, indent=2, ensure_ascii=False)
                modified_count += 1
                logger.info("Saved changes to: report.json")
            except Exception as e:
                logger.error(f"Error saving report.json: {e}")
        
        logger.info(f"Total files saved: {modified_count}")
    
    def list_all_measures(self) -> Dict[str, List[str]]:
        """Get all measures organized by table"""
        all_measures = {}
        for tmdl_file in self.tmdl_files:
            measures = [m['name'] for m in tmdl_file.parsed_data.get('measures', [])]
            if measures:
                all_measures[tmdl_file.table_name] = measures
        return all_measures
    
    def preview_translations(self) -> Dict[str, List[str]]:
        """Preview what translations will be applied without making changes"""
        if not self.translation_mapping:
            return {"error": ["No translation mapping loaded"]}
        
        preview = {}
        all_measures = self.list_all_measures()
        
        for table_name, measures in all_measures.items():
            translations_for_table = []
            for measure in measures:
                if measure in self.translation_mapping:
                    translations_for_table.append(f"{measure} -> {self.translation_mapping[measure]}")
            
            if translations_for_table:
                preview[table_name] = translations_for_table
        
        return preview
    
    def get_translation_summary(self) -> Dict[str, Any]:
        """Get summary of translation mapping and potential matches"""
        if not self.translation_mapping:
            return {"error": "No translation mapping loaded"}
        
        all_measures = self.list_all_measures()
        flat_measures = [measure for measures in all_measures.values() for measure in measures]
        
        summary = {
            "total_translations_available": len(self.translation_mapping),
            "total_measures_in_model": len(flat_measures),
            "matches_found": 0,
            "measures_to_translate": [],
            "unmatched_measures": [],
            "unused_translations": []
        }
        
        for measure in flat_measures:
            if measure in self.translation_mapping:
                summary["matches_found"] += 1
                summary["measures_to_translate"].append(f"{measure} -> {self.translation_mapping[measure]}")
            else:
                summary["unmatched_measures"].append(measure)
        
        used_translations = set(measure for measures in all_measures.values() for measure in measures if measure in self.translation_mapping)
        summary["unused_translations"] = [trans for trans in self.translation_mapping.keys() if trans not in used_translations]
        
        return summary
    
    # Additional utility methods for table and column translations
    def translate_table_names(self) -> int:
        """Translate table names in model.tmdl"""
        # Placeholder for table name translation functionality
        logger.info("Table name translation not yet implemented")
        return 0
    
    def translate_column_names(self) -> int:
        """Translate column names in TMDL files"""
        # Placeholder for column name translation functionality
        logger.info("Column name translation not yet implemented")
        return 0
    
    def translate_hierarchy_names(self) -> int:
        """Translate hierarchy names"""
        # Placeholder for hierarchy translation functionality
        logger.info("Hierarchy name translation not yet implemented")
        return 0


def enhanced_main():
    """
    Enhanced main function with simplified workflow
    """
    print("\n" + "="*60)
    print("PBIP MULTI-LANGUAGE TRANSLATION TOOL - CLEANED VERSION")
    print("="*60)
    
    # Step 1: Get PBIP path
    pbip_path = input("Enter the path to your PBIP folder: ").strip()
    if not pbip_path or not Path(pbip_path).exists():
        print("Invalid PBIP path!")
        return
    
    # Step 2: Get translation folder path
    translation_folder = input("Enter the path to your translation folder (containing en_hn.json, en_fr.json, etc.): ").strip()
    if not translation_folder or not Path(translation_folder).exists():
        print("Invalid translation folder path!")
        return
    
    try:
        # Initialize editor
        print("\nInitializing PBIP Translation Editor...")
        editor = EnhancedPBIPTranslationEditor(pbip_path)
        editor.discover_tmdl_files()
        
        # Load translation folder (this will now clean single quotes first)
        print("Loading and cleaning translation files...")
        if not editor.load_translation_folder(translation_folder):
            print("Failed to load translation files!")
            return
        
        # Show available languages and current measures
        print(f"\nSupported languages: {', '.join(editor.supported_languages)}")
        
        print(f"\nCurrent measures found:")
        all_measures = editor.list_all_measures()
        total_measures = 0
        for table, measures in all_measures.items():
            print(f"\n{table}: {len(measures)} measures")
            for measure in measures:
                print(f"  - {measure}")
                total_measures += 1
        
        print(f"\nTotal measures found: {total_measures}")
        
        # Step 3: Auto-detect current language
        print("\n" + "="*40)
        print("LANGUAGE DETECTION")
        print("="*40)
        
        detected_language = editor._detect_current_language()
        print(f"Auto-detected current language: {detected_language}")
        print(f"Detection confidence: {editor.language_detection_confidence:.1f}%")
        
        # Confirm or override detection
        source_lang = input(f"Source language (detected: {detected_language}, press Enter to confirm or type different): ").strip().lower()
        if not source_lang:
            source_lang = detected_language
        
        if source_lang not in editor.supported_languages:
            print(f"Unsupported source language. Available: {editor.supported_languages}")
            return
        
        # Step 4: Get target language
        print(f"\nAvailable target languages: {[lang for lang in editor.supported_languages if lang != source_lang]}")
        target_lang = input("Enter target language: ").strip().lower()
        
        if target_lang not in editor.supported_languages:
            print(f"Unsupported target language. Available: {editor.supported_languages}")
            return
        
        if source_lang == target_lang:
            print("Source and target languages cannot be the same!")
            return
        
        # Step 5: Build translation mapping
        print(f"\nBuilding translation mapping: {source_lang} -> {target_lang}")
        translation_mapping = editor._build_translation_chain(source_lang, target_lang)
        
        if not translation_mapping:
            print("Could not build translation mapping!")
            return
        
        editor.translation_mapping = translation_mapping
        editor.source_language = source_lang
        editor.target_language = target_lang
        
        # Step 6: Preview translations
        print("\n" + "="*40)
        print("TRANSLATION PREVIEW")
        print("="*40)
        
        preview_count = 0
        for table, measures in all_measures.items():
            table_translations = []
            for measure in measures:
                if measure in translation_mapping:
                    table_translations.append(f"  {measure} -> {translation_mapping[measure]}")
                    preview_count += 1
            
            if table_translations:
                print(f"\n{table}:")
                for trans in table_translations:
                    print(trans)
        
        if preview_count == 0:
            print("No measures found for translation!")
            print("\nPossible reasons:")
            print("1. Measures are already in the target language")
            print("2. Translation file doesn't contain these measure names")
            print("3. Language detection was incorrect")
            print("4. Single quotes in translation files have been cleaned")
            return
        
        print(f"\nTotal measures to translate: {preview_count}")
        
        # Step 7: Confirm and apply translation
        confirm = input(f"\nProceed with translation? (y/n): ").lower()
        if confirm != 'y':
            print("Translation cancelled!")
            return
        
        print("\nApplying translations...")
        translation_summary = editor.translate_all_measures()
        
        print("Updating report.json...")
        editor._update_report_json_translations()
        
        print("Saving all changes...")
        editor.save_changes()
        
        print("\n" + "="*60)
        print("TRANSLATION COMPLETED SUCCESSFULLY!")
        print("="*60)
        print(f"Language: {source_lang} -> {target_lang}")
        print(f"Tables modified: {len(translation_summary)}")
        print(f"Total translations applied: {len(editor.applied_translations)}")
        
        print(f"\nTranslations applied:")
        for old_name, new_name in editor.applied_translations:
            print(f"  '{old_name}' -> '{new_name}'")
        
        print(f"\nBackup created in: {editor.backup_dir}")
        print("\nNext steps:")
        print("1. Open your .pbip file in Power BI Desktop")
        print("2. Verify all visuals show translated measure names")
        print("3. Check that calculations work correctly")
        print("4. Note: Single quotes have been cleaned from translation files")
        
    except Exception as e:
        print(f"\nError during translation: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    try:
        enhanced_main()
    except KeyboardInterrupt:
        print("\nOperation cancelled by user.")
    except Exception as e:
        print(f"\nAn error occurred: {e}")
    finally:
        print("\nExiting...")