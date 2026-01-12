import re
from pathlib import Path
from dataclasses import dataclass
from typing import List, Optional, Tuple

@dataclass
class PadData:
    number: str
    shape: str # rect, circle, oval, roundrect, custom
    center: Tuple[float, float]
    size: Tuple[float, float]
    rotation: float # Degrees
    layers: List[str]

class FootprintParser:
    """
    Parses KiCad .kicad_mod files to extract pad information for visualization.
    """
    
    def __init__(self, filepath: Path):
        self.filepath = Path(filepath)
        self.content = ""
        if self.filepath.exists():
            with open(self.filepath, 'r', encoding='utf-8') as f:
                self.content = f.read()

    def get_pads(self) -> List[PadData]:
        """Extracts all pads from the footprint file."""
        if not self.content:
            return []
            
        pads = []
        # Regex to match (pad "name" type shape (at x y [rot]) (size w h) ...)
        # This is a simplified regex approach. 
        # Since S-expressions can be nested and complex, we focus on the required fields.
        
        # Strategy: Find all (pad ...) blocks. 
        # We'll use a balancing parenthesis logic for robustness if regex fails, 
        # but for now, let's try to capture the main attributes.
        
        # Matches: (pad "1" smd rect (at -2.54 0) (size 1.27 2.54) ...)
        # Note: Pad number can be quoted "1" or unquoted 1 (older versions, though usually quoted in v6+)
        
        # Identify pad blocks
        # We will iterate through the string to find (pad ... )
        # A simple state machine is safer than one giant regex.
        
        tokens = self._tokenize(self.content)
        
        i = 0
        while i < len(tokens):
            if tokens[i] == '(' and tokens[i+1] == 'pad':
                # Start of a pad
                pad_tokens, next_i = self._extract_sexpr(tokens, i)
                pad_data = self._parse_pad_tokens(pad_tokens)
                if pad_data:
                    pads.append(pad_data)
                i = next_i
            else:
                i += 1
                
        return pads

    def _tokenize(self, text: str) -> List[str]:
        """Splits S-expression into tokens."""
        # Add spaces around parens to make splitting easier, but respect quotes
        # This is a naive tokenizer, but sufficient for structured S-expr
        # unless strings contain parens. KiCad strings usually don't contain unbalanced parens.
        
        # Better approach: Regex tokenizer
        # Matches: ( ) "string" non-space-string
        api_token_re = re.compile(r'\(|\)|"[^"]*"|[^\s()]+')
        return api_token_re.findall(text)

    def _extract_sexpr(self, tokens: List[str], start_index: int) -> Tuple[List[str], int]:
        """Extracts a single S-expression starting at start_index."""
        balance = 0
        result = []
        for i in range(start_index, len(tokens)):
            token = tokens[i]
            result.append(token)
            if token == '(':
                balance += 1
            elif token == ')':
                balance -= 1
                if balance == 0:
                    return result, i + 1
        return result, len(tokens)

    def _parse_pad_tokens(self, tokens: List[str]) -> Optional[PadData]:
        """Parses a list of tokens representing a (pad ...) block."""
        # Structure: (pad NAME TYPE SHAPE (at X Y R) (size W H) ...)
        # indices: 0='(', 1='pad', 2=NAME, 3=TYPE, 4=SHAPE
        
        if len(tokens) < 6:
            return None
            
        name = tokens[2].strip('"')
        # type = tokens[3] # smd, thru_hole, etc. (not strictly needed for vis if we just draw shape)
        shape = tokens[4]
        
        center = (0.0, 0.0)
        rotation = 0.0
        size = (1.0, 1.0)
        layers = []
        
        # Scan for (at ...) and (size ...)
        i = 5
        while i < len(tokens):
            if tokens[i] == '(' and i + 1 < len(tokens):
                key = tokens[i+1]
                sub_expr, next_i = self._extract_sexpr(tokens, i)
                
                if key == 'at':
                    # (at x y [rot])
                    if len(sub_expr) >= 4:
                        try:
                            center = (float(sub_expr[2]), float(sub_expr[3]))
                            if len(sub_expr) > 4 and sub_expr[4] != ')':
                                rotation = float(sub_expr[4])
                        except ValueError:
                            pass
                            
                elif key == 'size':
                    # (size w h)
                    if len(sub_expr) >= 4:
                        try:
                            size = (float(sub_expr[2]), float(sub_expr[3]))
                        except ValueError:
                            pass
                            
                elif key == 'layers':
                    # (layers "F.Cu" ...)
                    layers = [t.strip('"') for t in sub_expr[2:-1]]
                
                i = next_i
            else:
                i += 1

        return PadData(
            number=name,
            shape=shape,
            center=center,
            size=size,
            rotation=rotation,
            layers=layers
        )
