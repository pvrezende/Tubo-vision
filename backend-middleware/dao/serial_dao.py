from typing import Optional, Dict, Any, List
from typing_extensions import TypedDict
import logging
import threading
import serial
import serial.tools.list_ports

logger = logging.getLogger(__name__)


class ConnectionRequest(TypedDict):
    """Estrutura dos dados de requisição de conexão"""
    baudrate: int
    port: str


class ConnectionStatus(TypedDict):
    """Estrutura dos dados de status da conexão"""
    connected: bool
    port: Optional[str]
    error: Optional[str]


class SerialDAO:
    _serial_connection: Optional[serial.Serial] = None
    # proteção de concorrência para evitar leituras/escritas simultâneas na mesma porta
    _lock: "threading.RLock" = threading.RLock()

    @staticmethod
    def list_available_ports() -> List[Dict[str, Any]]:
        ports = serial.tools.list_ports.comports()
        result = [
            {
                "device": port.device,
                "description": port.description,
                "manufacturer": getattr(port, "manufacturer", None),
                "hwid": getattr(port, "hwid", None),
            }
            for port in ports
        ]
        logger.info("Serial ports discovered: %s", [p['device'] for p in result])
        return result

    @staticmethod
    def connect_to_port(request: ConnectionRequest) -> ConnectionStatus:
        baudrate = request.get("baudrate")
        port = request.get("port")
        logger.info("Tentando conectar à porta serial %s @ %s", port, baudrate)
        with SerialDAO._lock:
            try:
                if SerialDAO._serial_connection and SerialDAO._serial_connection.is_open:
                    logger.info("Serial já conectada em %s", SerialDAO._serial_connection.port)
                    return {"connected": True, "port": SerialDAO._serial_connection.port, "error": None}

                SerialDAO._serial_connection = serial.Serial(port=port, baudrate=baudrate, timeout=1)
                logger.info("Conectado à serial %s", port)
                return {"connected": True, "port": port, "error": None}
            except serial.SerialException as e:
                logger.exception("Falha ao conectar na porta serial %s", port)
                return {"connected": False, "port": None, "error": f"Erro ao conectar à porta serial: {str(e)}"}
            except Exception as e:
                logger.exception("Erro inesperado ao conectar na serial %s", port)
                return {"connected": False, "port": None, "error": f"Erro inesperado: {str(e)}"}

    @staticmethod
    def disconnect_port() -> ConnectionStatus:
        with SerialDAO._lock:
            try:
                if SerialDAO._serial_connection and SerialDAO._serial_connection.is_open:
                    port = SerialDAO._serial_connection.port
                    SerialDAO._serial_connection.close()
                    SerialDAO._serial_connection = None
                    logger.info("Desconectada serial %s", port)
                    return {"connected": False, "port": port, "error": None}
                logger.info("Disconnect chamado mas serial já desconectada")
                return {"connected": False, "port": None, "error": None}
            except Exception as e:
                logger.exception("Erro ao desconectar serial")
                return {"connected": False, "port": None, "error": str(e)}

    @staticmethod
    def get_connection_status() -> ConnectionStatus:
        if SerialDAO._serial_connection and SerialDAO._serial_connection.is_open:
            return {"connected": True, "port": SerialDAO._serial_connection.port, "error": None}
        return {"connected": False, "port": None, "error": None}

    @staticmethod
    def send_command(command: str) -> str:
        with SerialDAO._lock:
            if not SerialDAO._serial_connection or not SerialDAO._serial_connection.is_open:
                raise Exception("Serial não conectada!")
            # envia comando e aguarda resposta até newline ou timeout
            logger.info("Enviando comando serial: %s", command)
            SerialDAO._serial_connection.write(command.encode("utf-8") + b"\n")
            response_bytes = SerialDAO._serial_connection.readline()
            try:
                response = response_bytes.decode("utf-8", errors="replace").strip()
            except Exception:
                response = str(response_bytes)
            logger.info("Resposta recebida da serial: %s", response)
            return response

    @staticmethod
    def read_line(timeout: float = 1.0) -> str:
        """Lê uma linha da porta serial (sem enviar comando).

        - timeout: tempo máximo em segundos para aguardar (padrão 1.0).
        - retorna string vazia se nada for recebido dentro do timeout.
        """
        if not SerialDAO._serial_connection or not SerialDAO._serial_connection.is_open:
            raise Exception("Serial não conectada!")

        with SerialDAO._lock:
            prev_timeout = getattr(SerialDAO._serial_connection, "timeout", None)
            try:
                SerialDAO._serial_connection.timeout = timeout
                logger.debug("Lendo serial com timeout %s (prev %s)", timeout, prev_timeout)
                raw = SerialDAO._serial_connection.readline()
                if not raw:
                    # readline returned nothing — either timeout or no newline yet.
                    # check if there are bytes waiting without newline and read them.
                    waiting = getattr(SerialDAO._serial_connection, 'in_waiting', 0)
                    if waiting:
                        raw = SerialDAO._serial_connection.read(waiting)
                    else:
                        logger.debug("read_line: timeout, nenhum dado recebido")
                        return ""
                line = raw.decode("utf-8", errors="replace").strip()
                # Normaliza tokens gerados pelo firmware que contenham sufixos (ex.: "APROVADO_X")
                # - se a linha inteira for um token com sufixo textual, reduzir para o token puro
                # - preserva linhas que contenham valores numéricos (ex.: "APROVADO 1234")
                try:
                        # regex para identificar tokens de status (aprovado, reprovado, ok, ng) possivelmente seguidos de sufixos textuais
                        # exemplo: "APROVADO_X" será normalizado para "APROVADO"
                        # se a linha contém valores numéricos (ex: "APROVADO 1234"), não será normalizada
                    import re
                    m = re.match(r"^\s*(?P<tok>aprovad[ao]|reprovad[ao]|ok|ng)(?:[_A-Za-z]+)?\s*$", line, flags=re.I)
                    if m:
                            # Extrai o token principal e converte para maiúsculas
                        normalized = m.group("tok").upper()
                            # Loga a normalização feita
                        logger.debug("Normalizando linha serial '%s' -> '%s'", line, normalized)
                            # Substitui o valor original da linha pela versão normalizada
                        line = normalized
                except Exception:
                        # Em caso de erro na normalização, apenas ignora e segue
                    # não falhar a leitura por causa da normalização
                    pass

                logger.info("Linha lida da serial: %s", line)
                return line
            finally:
                # restaura timeout anterior (pode ser None)
                SerialDAO._serial_connection.timeout = prev_timeout
                logger.debug("Timeout restaurado para %s", prev_timeout)
