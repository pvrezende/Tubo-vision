from datetime import datetime
from typing import Optional

from models.item import Item
from schemas.item import ItemCreate, ItemUpdate


class ItemService:
    """Serviço de regras de negócio para Item."""

    def __init__(self) -> None:
        self._items: dict[int, Item] = {}
        self._next_id = 1

    def get_all(self) -> list[Item]:
        """Lista todos os itens."""
        return list(self._items.values())

    def get_by_id(self, item_id: int) -> Optional[Item]:
        """Busca um item por ID."""
        return self._items.get(item_id)

    def create(self, data: ItemCreate) -> Item:
        """Cria um novo item."""
        item = Item(
            id=self._next_id,
            name=data.name,
            description=data.description,
            is_active=data.is_active,
            created_at=datetime.utcnow(),
        )
        self._items[self._next_id] = item
        self._next_id += 1
        return item

    def update(self, item_id: int, data: ItemUpdate) -> Optional[Item]:
        """Atualiza um item existente."""
        item = self._items.get(item_id)
        if not item:
            return None
        update_dict = data.model_dump(exclude_unset=True)
        for key, value in update_dict.items():
            setattr(item, key, value)
        return item

    def delete(self, item_id: int) -> bool:
        """Remove um item."""
        if item_id in self._items:
            del self._items[item_id]
            return True
        return False


# Instância singleton para uso nos controllers
item_service = ItemService()
