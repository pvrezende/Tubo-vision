from typing import List, Dict, Any
from dao.serial_dao import SerialDAO, ConnectionRequest, ConnectionStatus
import logging
import serial
import serial.tools.list_ports

logger = logging.getLogger(__name__)


class SerialService:
    @staticmethod
    def listar_portas() -> List[dict]:
        ports = SerialDAO.list_available_ports()
        logger.info("listar_portas -> %d portas", len(ports))
        return ports

    @staticmethod
    async def conectar(request: ConnectionRequest) -> ConnectionStatus:
        # request expected as dict-like TypedDict
        try:
            status = SerialDAO.connect_to_port(request)
            if status["connected"]:
                logger.info(f"Conectado à porta {status.get('port')}")
            else:
                logger.warning("Falha ao conectar serial: %s", status.get("error"))
            return status
        except serial.SerialException as e:
            error_msg = f"Erro ao conectar à porta serial: {str(e)}"
            logger.error(error_msg)
            return {"connected": False, "port": None, "error": error_msg}
        except Exception as e:
            error_msg = f"Erro inesperado: {str(e)}"
            logger.error(error_msg)
            return {"connected": False, "port": None, "error": error_msg}

    @staticmethod
    async def desconectar() -> ConnectionStatus:
        try:
            status = SerialDAO.disconnect_port()
            logger.info("desconectar -> %s", status)
            return status
        except Exception as e:
            error_msg = f"Erro ao desconectar: {str(e)}"
            logger.error(error_msg)
            return {"connected": False, "port": None, "error": error_msg}

    @staticmethod
    def obter_status() -> ConnectionStatus:
        try:
            status = SerialDAO.get_connection_status()
            logger.debug("obter_status -> %s", status)
            return status
        except Exception as e:
            logger.exception("Erro em obter_status")
            return {"connected": False, "port": None, "error": str(e)}

    @staticmethod
    def read(timeout: float = 1.0) -> str:
        """Lê uma linha da serial através do DAO (timeout em segundos)."""
        logger.debug("serial_service.read(timeout=%s)", timeout)
        try:
            line = SerialDAO.read_line(timeout=timeout)
            logger.debug("serial_service.read -> %s", line)
            return line
        except Exception as e:
            logger.exception("Erro em serial_service.read")
            raise


serial_service = SerialService()