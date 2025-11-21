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
        
        # Translation support
        self.translation_mapping: Dict[str, str] = {}
        self.applied_translations: List[Tuple[str, str]] = []
        
        self._discover_structure()
        self._validate_structure()
    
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
        """Check if name needs quotes in DAX formulas (non-ASCII or special characters)"""
        # DAX requires quotes for names with non-ASCII characters, spaces, or special characters
        return bool(re.search(r'[^\x00-\x7F\w]|[\s\-]', name))
    
    def _format_dax_table_name(self, name: str) -> str:
        """Format table name for DAX with single quotes if needed"""
        return f"'{name}'" if self._needs_dax_quotes(name) else name
    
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
        """Enhanced M Query reference updating - catches table references in merges and joins but preserves source references"""
        updates_count = 0
        
        for tmdl_file in self.tmdl_files:
            original_content = tmdl_file.content
            
            # Enhanced M Query patterns that work with any table name - EXCLUDING source references
            m_query_update_patterns = [
                # partition TableName = m -> partition NewTableName = m
                 (rf'(\bpartition\s+){re.escape(old_name)}(\s*=\s*m)', rf'\g<1>{new_name}\g<2>'),

                # Table references in function calls (excluding source references)
                (rf'(\b(?:Table\.NestedJoin|Table\.Join|Table\.Combine|Table\.ExpandTableColumn|Table\.AddColumn|Table\.SelectColumns|Table\.TransformColumns|Table\.Group|Table\.Sort|Table\.Distinct|Table\.Filter|Table\.SelectRows|Table\.RemoveColumns|Table\.RenameColumns|Table\.ReorderColumns|Table\.InsertRows|Table\.RemoveRows|Table\.ReplaceRows|Table\.ReplaceValue|Table\.TransformRows|Table\.AddIndexColumn|Table\.AddKey|Table\.ReplaceMatchingRows|Table\.SplitColumn|Table\.CombineColumns|Table\.Pivot|Table\.Unpivot|Table\.Transpose|Table\.FromRecords|Table\.FromList|Table\.FromValue|Table\.FromPartitions|Table\.FromRows|Table\.FromColumns)\s*\([^,]*,\s*){re.escape(old_name)}(\s*[,\)])', 
                rf'\g<1>{new_name}\g<2>'),

                # Direct table references in M queries (excluding source patterns)
                (rf'(\s+){re.escape(old_name)}(\s*,)(?![^}}]*\[Data\])', rf'\g<1>{new_name}\g<2>'),

                # Table references in brackets/parentheses (but not source references)
                (rf'(\{{{{\s*){re.escape(old_name)}(\s*}}}})(?![^}}]*\[Data\])', rf'\1{new_name}\2'),
                (rf'(\(\s*){re.escape(old_name)}(\s*\))(?![^}}]*\[Data\])', rf'\g<1>{new_name}\g<2>'),

                # Table references in let/in expressions (excluding source patterns)
                (rf'(\bin\s+.*?){re.escape(old_name)}(\s*[,)])(?![^}}]*\[Data\])', rf'\g<1>{new_name}\g<2>'),

                # Specific fix for NestedJoin/Join patterns
                (rf'(Table\.(?:NestedJoin|Join)\s*\([^,]+,\s*[^,]+,\s*){re.escape(old_name)}(\s*,)', rf'\g<1>{new_name}\g<2>'),

                # Parameter list patterns (excluding source patterns)
                (rf'(,\s*){re.escape(old_name)}(\s*,)(?![^}}]*\[Data\])', rf'\g<1>{new_name}\g<2>'),
                (rf'(,\s*){re.escape(old_name)}(\s*\))(?![^}}]*\[Data\])', rf'\g<1>{new_name}\g<2>'),
                (rf'(\(\s*){re.escape(old_name)}(\s*,)(?![^}}]*\[Data\])', rf'\g<1>{new_name}\g<2>'),
                        ]
            
            # Apply update patterns while preserving source references
            for pattern, replacement in m_query_update_patterns:
                new_content = re.sub(pattern, replacement, tmdl_file.content, 
                                   flags=re.IGNORECASE | re.MULTILINE)
                if new_content != tmdl_file.content:
                    logger.info(f"Applied M Query pattern in {tmdl_file.table_name}")
                tmdl_file.content = new_content
            
            # Additional check to preserve source patterns explicitly
            # Restore original source references if they were accidentally changed
            source_patterns = [
                rf'Source\{{[^}}]*Item=\"{re.escape(new_name)}\"[^}}]*\}}\[Data\]',
                rf'Source\{{[^}}]*Name=\"{re.escape(new_name)}\"[^}}]*\}}\[Data\]',
                rf'Source\{{[^}}]*Worksheet=\"{re.escape(new_name)}\"[^}}]*\}}\[Data\]',
                rf'{re.escape(new_name)}_Sheet\s*=\s*Source',
            ]
            
            # If any source patterns with new name exist, restore original name in sources
            for pattern in source_patterns:
                if re.search(pattern, tmdl_file.content, re.IGNORECASE):
                    # Restore original name in source references only
                    tmdl_file.content = re.sub(
                        rf'(Source\{{[^}}]*Item=\"){re.escape(new_name)}(\"[^}}]*\}}\[Data\])',
                        rf'\g<1>{old_name}\g<2>',
                        tmdl_file.content,
                        flags=re.IGNORECASE
                    )
                    tmdl_file.content = re.sub(
                        rf'(Source\{{[^}}]*Name=\"){re.escape(new_name)}(\"[^}}]*\}}\[Data\])',
                        rf'\g<1>{old_name}\g<2>',
                        tmdl_file.content,
                        flags=re.IGNORECASE
                    )
                    tmdl_file.content = re.sub(
                        rf'(Source\{{[^}}]*Worksheet=\"){re.escape(new_name)}(\"[^}}]*\}}\[Data\])',
                        rf'\g<1>{old_name}\g<2>',
                        tmdl_file.content,
                        flags=re.IGNORECASE
                    )
                    tmdl_file.content = re.sub(
                        rf'{re.escape(new_name)}_Sheet(\s*=\s*Source)',
                        rf'{old_name}_Sheet\g<1>',
                        tmdl_file.content,
                        flags=re.IGNORECASE
                    )
                    logger.info(f"Preserved original source references for '{old_name}' in {tmdl_file.table_name}")
            
            if tmdl_file.content != original_content:
                tmdl_file.is_modified = True
                updates_count += 1
                logger.info(f"Updated enhanced M Query references in '{tmdl_file.table_name}'")
        
        return updates_count
    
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

    def ensure_all_non_ascii_table_names_quoted(self, old_name: str, new_name: str) -> int:
        """
        Post-processing step to ensure non-ASCII table names are quoted ONLY in DAX contexts
        (measures, calculated columns, field parameters) but NOT in M Query contexts.
        
        This function handles both quoted and unquoted table names in the rename process.
        """
        updates_count = 0
        
        # Only process if new table name contains non-ASCII characters
        if not self._needs_dax_quotes(new_name):
            return 0
        
        logger.info(f"Post-processing: Ensuring '{new_name}' is quoted in DAX contexts only")
        
        for tmdl_file in self.tmdl_files:
            original_content = tmdl_file.content
            
            # Split content into sections to identify DAX vs M Query contexts
            lines = tmdl_file.content.split('\n')
            updated_lines = []
            in_m_query = False
            in_dax_context = False
            
            for line in lines:
                # Check if we're entering M Query section
                if re.match(r'\s*partition\s+.*=\s*m\s*$', line, re.IGNORECASE):
                    in_m_query = True
                    in_dax_context = False
                    updated_lines.append(line)
                    continue
                # Check if we're leaving M Query section
                elif in_m_query and re.match(r'\s*annotation\s+', line, re.IGNORECASE):
                    in_m_query = False
                    in_dax_context = False
                    updated_lines.append(line)
                    continue
                # Check if we're entering DAX contexts (measures, calculated columns, field parameters)
                elif re.match(r'\s*(measure|column.*=|.*=\s*(?:SELECTCOLUMNS|IF|CALCULATE|FILTER|SUMX|AVERAGEX))', line, re.IGNORECASE):
                    in_dax_context = True
                    in_m_query = False
                # Check if we're leaving DAX context
                elif in_dax_context and (re.match(r'\s*(column\s+\w+\s*$|formatString:|lineageTag:|summarizeBy:|sourceColumn:|annotation)', line, re.IGNORECASE)):
                    in_dax_context = False
                
                # If we're in M Query section, don't modify the line
                if in_m_query:
                    updated_lines.append(line)
                    continue
                
                # For DAX contexts, ensure proper quoting
                if in_dax_context or re.search(r'(SELECTCOLUMNS|FILTER|CALCULATE|SUMX|AVERAGEX|MINX|MAXX|COUNTX)', line, re.IGNORECASE):
                    updated_line = line
                    
                    # Handle both scenarios:
                    # 1. If we just renamed old_name to new_name, and new_name needs quotes
                    # 2. If there are existing unquoted instances of new_name that need quotes
                    
                    # Pattern 1: Unquoted new_name followed by [
                    unquoted_pattern = rf"(?<!')(?<!\")\b{re.escape(new_name)}(?=\s*\[)"
                    if re.search(unquoted_pattern, updated_line):
                        quoted_name = f"'{new_name}'"
                        updated_line = re.sub(unquoted_pattern, quoted_name, updated_line)
                        logger.debug(f"Quoted unquoted table name: {new_name} -> {quoted_name}")
                    
                    # Pattern 2: Unquoted new_name as function parameter
                    func_param_pattern = rf"(\b(?:SUMX|AVERAGEX|MINX|MAXX|COUNTX|FILTER|ALL|VALUES|DISTINCT)\s*\(\s*){re.escape(new_name)}(\s*[,\)])"
                    if re.search(func_param_pattern, updated_line, re.IGNORECASE):
                        quoted_name = f"'{new_name}'"
                        updated_line = re.sub(func_param_pattern, rf"\g<1>{quoted_name}\g<2>", updated_line, flags=re.IGNORECASE)
                        logger.debug(f"Quoted function parameter: {new_name} -> {quoted_name}")
                    
                    # Pattern 3: Standalone unquoted new_name in expressions
                    standalone_pattern = rf"(\s){re.escape(new_name)}(\s*[,\)])"
                    if re.search(standalone_pattern, updated_line):
                        quoted_name = f"'{new_name}'"
                        updated_line = re.sub(standalone_pattern, rf"\g<1>{quoted_name}\g<2>", updated_line)
                        logger.debug(f"Quoted standalone table name: {new_name} -> {quoted_name}")
                    
                    updated_lines.append(updated_line)
                else:
                    updated_lines.append(line)
            
            new_content = '\n'.join(updated_lines)
            
            if new_content != tmdl_file.content:
                tmdl_file.content = new_content
                tmdl_file.is_modified = True
                updates_count += 1
                logger.info(f"Post-processed DAX quoting in '{tmdl_file.table_name}'")
        
        return updates_count


    def ensure_all_non_ascii_table_names_quoted(self, table_name: str) -> int:
        """
        Post-processing step to ensure non-ASCII table names are quoted ONLY in DAX contexts
        (measures, calculated columns, field parameters) but NOT in M Query contexts
        """
        updates_count = 0
        
        # Only process if table name contains non-ASCII characters
        if not self._needs_dax_quotes(table_name):
            return 0
        
        logger.info(f"Post-processing: Ensuring '{table_name}' is quoted in DAX contexts only")
        
        for tmdl_file in self.tmdl_files:
            original_content = tmdl_file.content
            
            # Split content into sections to identify DAX vs M Query contexts
            lines = tmdl_file.content.split('\n')
            updated_lines = []
            in_m_query = False
            in_dax_context = False
            
            for line in lines:
                # Check if we're entering M Query section
                if re.match(r'\s*partition\s+.*=\s*m\s*$', line, re.IGNORECASE):
                    in_m_query = True
                    in_dax_context = False
                    updated_lines.append(line)
                    continue
                # Check if we're leaving M Query section
                elif in_m_query and re.match(r'\s*annotation\s+', line, re.IGNORECASE):
                    in_m_query = False
                    in_dax_context = False
                    updated_lines.append(line)
                    continue
                # Check if we're entering DAX contexts (measures, calculated columns, field parameters)
                elif re.match(r'\s*(measure|column.*=|.*=\s*(?:SELECTCOLUMNS|IF|CALCULATE|FILTER|SUMX|AVERAGEX))', line, re.IGNORECASE):
                    in_dax_context = True
                    in_m_query = False
                # Check if we're leaving DAX context
                elif in_dax_context and (re.match(r'\s*(column\s+\w+\s*$|formatString:|lineageTag:|summarizeBy:|sourceColumn:|annotation)', line, re.IGNORECASE)):
                    in_dax_context = False
                
                # If we're in M Query section, don't modify the line
                if in_m_query:
                    updated_lines.append(line)
                    continue
                
                # For DAX contexts (measures, calculated columns, field parameters), apply quoting
                if in_dax_context or re.search(r'(SELECTCOLUMNS|FILTER|CALCULATE|SUMX|AVERAGEX|MINX|MAXX|COUNTX)', line, re.IGNORECASE):
                    # Find all unquoted instances of the table name
                    unquoted_pattern = rf"(?<!')(?<!\")\b{re.escape(table_name)}(?=[\[,)\s])"
                    quoted_name = f"'{table_name}'"
                    updated_line = re.sub(unquoted_pattern, quoted_name, line)
                    updated_lines.append(updated_line)
                else:
                    updated_lines.append(line)
            
            new_content = '\n'.join(updated_lines)
            
            if new_content != tmdl_file.content:
                tmdl_file.content = new_content
                tmdl_file.is_modified = True
                updates_count += 1
                logger.info(f"Post-processed non-ASCII quotes in DAX contexts of '{tmdl_file.table_name}'")
        
        return updates_count

    # def update_dax_references_comprehensive(self, old_name: str, new_name: str) -> int:
    #     """Enhanced DAX reference updating - handles all variations with proper quoting for non-ASCII names"""
    #     updates_count = 0
        
    #     # Format names for DAX - ensure non-ASCII names are quoted
    #     dax_formatted_old = self._format_dax_table_name(old_name)
    #     dax_formatted_new = self._format_dax_table_name(new_name)
        
    #     logger.info(f"DAX Update: '{old_name}' (DAX: {dax_formatted_old}) -> '{new_name}' (DAX: {dax_formatted_new})")
        
    #     # Enhanced DAX patterns to handle both quoted and unquoted table names
    #     dax_patterns = []
        
    #     # Pattern 1: Basic table[column] references
    #     # Handle both quoted and unquoted old names
    #     if old_name != dax_formatted_old:  # old name was quoted
    #         dax_patterns.append((rf'{re.escape(dax_formatted_old)}\[', f'{dax_formatted_new}['))
    #     else:  # old name was unquoted
    #         dax_patterns.append((rf'\b{re.escape(old_name)}\[', f'{dax_formatted_new}['))
        
    #     # Pattern 2: Function references with table names as parameters
    #     function_list = '|'.join([
    #         'SUM', 'SUMX', 'AVERAGE', 'AVERAGEX', 'MIN', 'MINX', 'MAX', 'MAXX',
    #         'COUNT', 'COUNTA', 'COUNTBLANK', 'COUNTROWS', 'COUNTX', 'COUNTAX',
    #         'FILTER', 'ALL', 'ALLNOBLANKROW', 'ALLSELECTED', 'VALUES', 'DISTINCT',
    #         'RELATED', 'RELATEDTABLE', 'LOOKUPVALUE', 'CALCULATE', 'CALCULATETABLE',
    #         'FIND', 'SEARCH', 'SELECTEDVALUE', 'HASONEVALUE', 'HASONEFILTER',
    #         'CONCATENATEX', 'RANKX'
    #     ])
        
    #     # Handle quoted old names in function calls
    #     if old_name != dax_formatted_old:
    #         dax_patterns.append((
    #             rf'(\b(?:{function_list})\s*\(\s*){re.escape(dax_formatted_old)}(\s*[\[,\)])',
    #             rf'\g<1>{dax_formatted_new}\g<2>'
    #         ))
    #     else:
    #         dax_patterns.append((
    #             rf'(\b(?:{function_list})\s*\(\s*){re.escape(old_name)}(\s*[\[,\)])',
    #             rf'\g<1>{dax_formatted_new}\g<2>'
    #         ))
        
    #     # Pattern 3: Table references in complex expressions
    #     # Multi-line DAX expressions
    #     if old_name != dax_formatted_old:
    #         dax_patterns.append((rf'(\n\s*){re.escape(dax_formatted_old)}(\s*[\[,])', rf'\g<1>{dax_formatted_new}\g<2>'))
    #     else:
    #         dax_patterns.append((rf'(\n\s*){re.escape(old_name)}(\s*[\[,])', rf'\g<1>{dax_formatted_new}\g<2>'))
        
    #     # Pattern 4: First argument of iterator/time-intel functions (enhanced for multiline)
    #     table_functions = '|'.join([
    #         'SUMX', 'AVERAGEX', 'MINX', 'MAXX', 'COUNTX', 'COUNTAX',
    #         'FILTER', 'ALL', 'ALLNOBLANKROW', 'ALLSELECTED', 'VALUES',
    #         'DISTINCT', 'CALCULATETABLE',
    #         'TOTALYTD', 'TOTALQTD', 'TOTALMTD'
    #     ])

    #     if old_name != dax_formatted_old:
    #         dax_patterns.append((
    #             rf'(\b(?:{table_functions})\s*\(\s*[\r\n]*\s*){re.escape(dax_formatted_old)}([\s\r\n]*,)',
    #             rf'\g<1>{dax_formatted_new}\g<2>'
    #         ))
    #     else:
    #         dax_patterns.append((
    #             rf'(\b(?:{table_functions})\s*\(\s*[\r\n]*\s*){re.escape(old_name)}([\s\r\n]*,)',
    #             rf'\g<1>{dax_formatted_new}\g<2>'
    #         ))

    #     # Pattern 5: Standalone table references in expressions
    #     if old_name != dax_formatted_old:
    #         dax_patterns.append((rf'(\s+){re.escape(dax_formatted_old)}(\s*[\[,)])', rf'\g<1>{dax_formatted_new}\g<2>'))
    #     else:
    #         dax_patterns.append((rf'(\s+){re.escape(old_name)}(\s*[\[,)])', rf'\g<1>{dax_formatted_new}\g<2>'))
        
    #     # Pattern 6: Handle measures in .tmdl files specifically
    #     if old_name != dax_formatted_old:
    #         # For quoted old names, ensure new names are properly quoted
    #         dax_patterns.append((
    #             rf'(\s){re.escape(dax_formatted_old)}(\s*\[)',
    #             rf'\g<1>{dax_formatted_new}\g<2>'
    #         ))
    #     else:
    #         # For unquoted old names, ensure new names are properly quoted if needed
    #         dax_patterns.append((
    #             rf'(\s){re.escape(old_name)}(\s*\[)',
    #             rf'\g<1>{dax_formatted_new}\g<2>'
    #         ))

    #     # Pattern 7: Unquoted table names as first parameter in iterator functions (measures context)
    #     iterator_functions = '|'.join([
    #         'SUMX', 'AVERAGEX', 'MINX', 'MAXX', 'COUNTX', 'COUNTAX'
    #     ])

    #     # This handles cases like: SUMX(\n    बिक्री_आदेश_विवरण,\n    'बिक्री_आदेश_विवरण'[column])
    #     dax_patterns.append((
    #         rf'(\b(?:{iterator_functions})\s*\(\s*[\r\n]*\s*){re.escape(old_name)}(\s*,)',
    #         rf'\g<1>{dax_formatted_new}\g<2>'
    #     ))

    #     # Pattern 8: Handle multiline DAX in measures with indentation
    #     dax_patterns.append((
    #         rf'(\n\s+){re.escape(old_name)}(\s*,\s*\n)',
    #         rf'\g<1>{dax_formatted_new}\g<2>'
    #     ))

    #     # Also handle the case where there are spaces around the table name
    #     dax_patterns.append((
    #         rf'(\(\s*[\r\n]*\s*){re.escape(old_name)}(\s*,)',
    #         rf'\g<1>{dax_formatted_new}\g<2>'
    #     ))
        
    #     # Apply patterns to all TMDL files
    #     for tmdl_file in self.tmdl_files:
    #         original_content = tmdl_file.content
            
    #         # Apply each DAX pattern
    #         for pattern, replacement in dax_patterns:
    #             new_content = re.sub(pattern, replacement, tmdl_file.content, flags=re.IGNORECASE | re.MULTILINE)
    #             if new_content != tmdl_file.content:
    #                 tmdl_file.content = new_content
    #                 logger.info(f"Applied DAX pattern in '{tmdl_file.table_name}': {pattern[:50]}...")
            
    #         # Check if any changes were made
    #         if tmdl_file.content != original_content:
    #             tmdl_file.is_modified = True
    #             updates_count += 1
    #             logger.info(f"Updated DAX references in '{tmdl_file.table_name}'")
                
    #             # Log a sample of changes for debugging
    #             if logger.level <= logging.DEBUG:
    #                 changes = []
    #                 orig_lines = original_content.split('\n')
    #                 new_lines = tmdl_file.content.split('\n')
    #                 for i, (orig, new) in enumerate(zip(orig_lines, new_lines)):
    #                     if orig != new:
    #                         changes.append(f"Line {i+1}: '{orig.strip()}' -> '{new.strip()}'")
    #                         if len(changes) >= 3:  # Show first 3 changes
    #                             break
    #                 for change in changes:
    #                     logger.debug(change)
        
    #     logger.info(f"DAX references update complete. Files modified: {updates_count}")
    #     return updates_count

    # def update_dax_references_comprehensive(self, old_name: str, new_name: str) -> int:
    #     """Enhanced DAX reference updating - handles all variations with proper quoting for non-ASCII names"""
    #     updates_count = 0

    #     # Format names for DAX - ensure non-ASCII names are quoted
    #     dax_formatted_old = self._format_dax_table_name(old_name)
    #     dax_formatted_new = self._format_dax_table_name(new_name)

    #     logger.info(f"DAX Update: '{old_name}' (DAX: {dax_formatted_old}) -> '{new_name}' (DAX: {dax_formatted_new})")

    #     # Always replace BOTH quoted and unquoted old forms
    #     old_variants = set([old_name, dax_formatted_old])

    #     dax_patterns = []
    #     function_list = '|'.join([
    #         'SUM', 'SUMX', 'AVERAGE', 'AVERAGEX', 'MIN', 'MINX', 'MAX', 'MAXX',
    #         'COUNT', 'COUNTA', 'COUNTBLANK', 'COUNTROWS', 'COUNTX', 'COUNTAX',
    #         'FILTER', 'ALL', 'ALLNOBLANKROW', 'ALLSELECTED', 'VALUES', 'DISTINCT',
    #         'RELATED', 'RELATEDTABLE', 'LOOKUPVALUE', 'CALCULATE', 'CALCULATETABLE',
    #         'FIND', 'SEARCH', 'SELECTEDVALUE', 'HASONEVALUE', 'HASONEFILTER',
    #         'CONCATENATEX', 'RANKX'
    #     ])

    #     for variant in old_variants:
    #         # Table[column] style
    #         dax_patterns.append((rf'{re.escape(variant)}\[', f'{dax_formatted_new}['))

    #         # Function(table, ...) style
    #         dax_patterns.append((
    #             rf'(\b(?:{function_list})\s*\(\s*){re.escape(variant)}(\s*[\[,\)])',
    #             rf'\1{dax_formatted_new}\2'
    #         ))

    #         # Standalone/multiline occurrences
    #         dax_patterns.append((rf'(\s+){re.escape(variant)}(\s*[\[,)])', rf'\1{dax_formatted_new}\2'))
    #         dax_patterns.append((rf'(\n\s*){re.escape(variant)}(\s*[\[,])', rf'\1{dax_formatted_new}\2'))

    #     # Apply patterns
    #     for tmdl_file in self.tmdl_files:
    #         original_content = tmdl_file.content
    #         for pattern, replacement in dax_patterns:
    #             new_content = re.sub(pattern, replacement, tmdl_file.content,
    #                                 flags=re.IGNORECASE | re.MULTILINE)
    #             if new_content != tmdl_file.content:
    #                 tmdl_file.content = new_content
    #                 logger.info(f"Applied DAX replacement in {tmdl_file.table_name}: {pattern[:40]}...")

    #         if tmdl_file.content != original_content:
    #             tmdl_file.is_modified = True
    #             updates_count += 1

    #     return updates_count

    def update_dax_references_comprehensive(self, old_name: str, new_name: str) -> int:
        """Replace table refs in DAX, handling BOTH quoted and unquoted forms everywhere."""
        updates_count = 0

        # DAX-safe formats
        dax_formatted_old = self._format_dax_table_name(old_name)   # likely unquoted for ASCII
        dax_formatted_new = self._format_dax_table_name(new_name)   # quoted for non-ASCII

        logger.info(f"DAX Update: '{old_name}' (DAX: {dax_formatted_old}) -> '{new_name}' (DAX: {dax_formatted_new})")

        # ✅ include BOTH forms explicitly
        quoted_old = f"'{old_name}'"
        old_variants = {old_name, quoted_old, dax_formatted_old}

        function_list = '|'.join([
            'SUM','SUMX','AVERAGE','AVERAGEX','MIN','MINX','MAX','MAXX',
            'COUNT','COUNTA','COUNTBLANK','COUNTROWS','COUNTX','COUNTAX',
            'FILTER','ALL','ALLNOBLANKROW','ALLSELECTED','VALUES','DISTINCT',
            'RELATED','RELATEDTABLE','LOOKUPVALUE','CALCULATE','CALCULATETABLE',
            'FIND','SEARCH','SELECTEDVALUE','HASONEVALUE','HASONEFILTER',
            'CONCATENATEX','RANKX'
        ])

        table_functions = '|'.join([
            'SUMX','AVERAGEX','MINX','MAXX','COUNTX','COUNTAX',
            'FILTER','ALL','ALLNOBLANKROW','ALLSELECTED','VALUES',
            'DISTINCT','CALCULATETABLE','TOTALYTD','TOTALQTD','TOTALMTD'
        ])

        dax_patterns = []
        for variant in old_variants:
            # Table[column]
            dax_patterns.append((rf"{re.escape(variant)}\[", f"{dax_formatted_new}["))

            # Function(table, ...)
            dax_patterns.append((
                rf"(\b(?:{function_list})\s*\(\s*){re.escape(variant)}(\s*[\[,\)])",
                rf"\1{dax_formatted_new}\2"
            ))

            # Iterator/table-first-arg (multiline-safe)
            dax_patterns.append((
                rf"(\b(?:{table_functions})\s*\(\s*[\r\n]*\s*){re.escape(variant)}([\s\r\n]*,)",
                rf"\1{dax_formatted_new}\2"
            ))

            # Standalone / multiline occurrences before [ , ) or [
            dax_patterns.append((rf"(\s+){re.escape(variant)}(\s*[\[,)])", rf"\1{dax_formatted_new}\2"))
            dax_patterns.append((rf"(\n\s*){re.escape(variant)}(\s*[\[,])", rf"\1{dax_formatted_new}\2"))

        # Apply to all TMDL files
        for tmdl_file in self.tmdl_files:
            original = tmdl_file.content
            for pattern, replacement in dax_patterns:
                tmdl_file.content = re.sub(pattern, replacement, tmdl_file.content,
                                        flags=re.IGNORECASE | re.MULTILINE)
            if tmdl_file.content != original:
                tmdl_file.is_modified = True
                updates_count += 1
                logger.info(f"Updated DAX references in '{tmdl_file.table_name}'")

        return updates_count



    def comprehensive_rename_table(self, old_name: str, new_name: str, 
                                create_backup: bool = True) -> Dict[str, Any]:
        """
        Complete table rename with translation support
        
        Args:
            old_name: Current table name
            new_name: New table name (can be translated name)
            create_backup: Whether to create backup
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
            
            # Step 2: Update M Query references (ENHANCED version)
            logger.info("Step 2: Updating enhanced M Query references...")
            m_query_updates = self.update_m_query_references_enhanced(old_name, new_name)
            results['updates']['m_query_references'] = m_query_updates > 0
            
            # Step 3: Enhanced comprehensive DAX reference updates (with proper quoting)
            logger.info("Step 3: Updating comprehensive DAX references with proper quoting...")
            
            dax_updates = self.update_dax_references_comprehensive(old_name, new_name)
            results['updates']['dax_references'] = dax_updates > 0
            
            # Step 4: Fix internal table DAX references (with proper quoting)
            logger.info("Step 4: Fixing internal table DAX references...")
            results['updates']['internal_references_fix'] = self.fix_internal_table_references(old_name, new_name)
            
            # Step 4.5: Ensure all non-ASCII table names are quoted (POST-PROCESSING)
            logger.info("Step 4.5: Post-processing - ensuring all non-ASCII table names are quoted...")
            quote_updates = self.ensure_all_non_ascii_table_names_quoted(new_name)
            results['updates']['non_ascii_quoting'] = quote_updates > 0
            
            # Step 5: Save TMDL files
            logger.info("Step 5: Saving TMDL files...")
            saved_files = self.save_all_modified_files()
            
            # Step 6: Update relationships.tmdl
            logger.info("Step 6: Updating relationships.tmdl...")
            results['updates']['relationships_tmdl'] = self.update_relationships_tmdl(old_name, new_name)
            
            # Step 7: Update model.tmdl
            logger.info("Step 7: Updating model.tmdl...")
            results['updates']['model_tmdl'] = self.update_model_tmdl(old_name, new_name)
            
            # Step 8: Update auto-generated date tables (with proper DAX quoting)
            logger.info("Step 8: Updating auto-generated date tables...")
            auto_date_updates = self.update_auto_date_tables(old_name, new_name)
            results['updates']['auto_date_tables'] = auto_date_updates > 0
            
            # Step 9: Fix report.json visual references
            logger.info("Step 9: Fixing report.json visual references...")
            results['updates']['report_json_fix'] = self.fix_report_json_visuals(old_name, new_name)
            
            # Step 10: Fix diagramLayout.json nodeIndex references
            logger.info("Step 10: Fixing diagramLayout.json nodeIndex references...")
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
        """Update relationships.tmdl with proper quote handling"""
        if not self.relationships_path.exists():
            logger.warning("relationships.tmdl not found")
            return False
        
        try:
            with open(self.relationships_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            original_content = content

            # Quote table names if they contain spaces, non-ASCII, or special chars
            def format_table_name(name: str) -> str:
                if re.search(r"[^A-Za-z0-9_]", name):  # anything not safe identifier
                    return f"'{name}'"
                return name

            formatted_new_name = format_table_name(new_name)
            
            # Patterns to replace in relationships.tmdl
            relationship_patterns = [
                # fromColumn: OldName.Column
                (rf'(\bfromColumn\s*:\s*)(["\']?){re.escape(old_name)}(\2?\.\w+)',
                rf'\g<1>{formatted_new_name}\g<3>'),

                # toColumn: OldName.Column
                (rf'(\btoColumn\s*:\s*)(["\']?){re.escape(old_name)}(\2?\.\w+)',
                rf'\g<1>{formatted_new_name}\g<3>'),
            ]
            
            changes_made = False
            for pattern, replacement in relationship_patterns:
                new_content = re.sub(pattern, replacement, content, flags=re.IGNORECASE)
                if new_content != content:
                    content = new_content
                    changes_made = True
            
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
        Apply translations to all tables that have translations available
        
        Returns:
            Dict containing results of all table translations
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


# ENHANCED INTERACTIVE FUNCTIONS
def interactive_table_rename_with_translation(pbip_path: str) -> Dict[str, Any]:
    """
    Enhanced interactive function to rename tables with translation support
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
        
        # Ask if user wants to use translation file
        use_translation = input("\nDo you have a translation JSON file? (y/n): ").lower().strip() == 'y'
        
        if use_translation:
            translation_path = input("Enter the path to your translation JSON file: ").strip()
            if translation_path and Path(translation_path).exists():
                if renamer.load_translation_mapping(translation_path):
                    print("Translation mapping loaded successfully!")
                    
                    # Show translation preview
                    preview = renamer.preview_table_translations()
                    if preview:
                        print(f"\nAvailable translations for tables:")
                        for old_name, new_name in preview.items():
                            print(f"  • {old_name} -> {new_name}")
                        
                        # Ask if user wants to translate all or select individual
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
                print("Invalid translation file path.")
        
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
    Direct function to rename a table with translation support
    """
    try:
        renamer = EnhancedPBIPTableRenamer(pbip_path)
        
        # Set custom paths if provided
        renamer.set_custom_paths(report_path)
        
        # Load translation mapping if provided
        if translation_path:
            renamer.load_translation_mapping(translation_path)
        
        # Discover tables
        tables = renamer.discover_tables()
        logger.info(f"Discovered tables: {[t.table_name for t in tables]}")
        
        # If no specific table names provided, translate all available
        if not old_name and not new_name and translation_path:
            logger.info("No specific table names provided. Translating all available tables.")
            return renamer.translate_all_tables()
        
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


# MAIN EXECUTION
def main():
    """Main function for enhanced PBIP table renaming with translation support"""
    print("=" * 70)
    print("ENHANCED PBIP TABLE RENAMER WITH TRANSLATION SUPPORT")
    print("=" * 70)
    print("This tool renames tables in your PBIP project with:")
    print("  • Translation support (JSON mapping files)")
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
    print("2. Translation mode (use JSON translation file)")
    print("3. Interactive mode (browse and select)")
    
    while True:
        mode = input("Select mode (1/2/3): ").strip()
        if mode in ['1', '2', '3']:
            break
        print("Please enter 1, 2, or 3")
    
    if mode == '3':
        # Interactive mode
        result = interactive_table_rename_with_translation(pbip_path)
        
    elif mode == '2':
        # Translation mode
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
        
        # Optional translation file
        translation_path = input("Enter translation JSON file path (optional, press Enter to skip): ").strip()
        if translation_path and not Path(translation_path).exists():
            print("Warning: Translation file path does not exist. Proceeding without translation.")
            translation_path = None
        
        result = rename_table_with_translation_support(
            pbip_path=pbip_path,
            old_name=old_name,
            new_name=new_name,
            translation_path=translation_path
        )
    
    # Display results
    print("\n" + "=" * 70)
    print("OPERATION RESULTS")
    print("=" * 70)
    
    if result['success']:
        if 'total_translations' in result:
            # Batch translation results
            print("✓ BATCH TRANSLATION SUCCESSFUL!")
            print(f"Tables translated: {result['total_translations']}")
            
            for translated in result['tables_translated']:
                print(f"  ✓ {translated['old_name']} -> {translated['new_name']}")
            
            if result['translation_errors']:
                print(f"\nErrors: {len(result['translation_errors'])}")
                for error in result['translation_errors']:
                    print(f"  ✗ {error['old_name']}: {error['error']}")
        else:
            # Single table results
            print("✓ RENAME SUCCESSFUL!")
            print(f"Renamed: {result['old_name']} -> {result['new_name']}")
            
            if result.get('is_translation'):
                print("✓ Translation applied from mapping file")
            
            print("\nPBIP Updates applied:")
            for component, updated in result['updates'].items():
                status = "✓" if updated else "○"
                print(f"  {status} {component}")
        
        print(f"\nBackup created at: {result['backup_path']}")
        print("\n✓ Your PBIP project has been updated successfully!")
        print("✓ Unicode table names and translation mappings are supported!")
        print("✓ DAX formulas with non-ASCII table names are properly quoted!")
        
    else:
        print("✗ OPERATION FAILED!")
        print(f"Error: {result['error']}")


if __name__ == "__main__":
    main()