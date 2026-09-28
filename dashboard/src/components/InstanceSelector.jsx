import React, { useState, useEffect } from 'react';
import { getInstances, getSummary, getHourly } from '../api';
import './InstanceSelector.css';

const InstanceSelector = ({ onInstanceChange, selectedInstance }) => {
  const [instances, setInstances] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    loadInstances();
  }, []);

  const loadInstances = async () => {
    try {
      const data = await getInstances();
      setInstances(data.instances || []);
    } catch (error) {
      console.error('Erro ao carregar instâncias:', error);
    } finally {
      setLoading(false);
    }
  };

  if (loading) {
    return (
      <div className="instance-selector loading">
        <span>Carregando instâncias...</span>
      </div>
    );
  }

  return (
    <div className="instance-selector">
      <label htmlFor="instance-select" className="instance-label">
        📍 Instância:
      </label>
      
      <select 
        id="instance-select"
        value={selectedInstance || ''}
        onChange={(e) => onInstanceChange(e.target.value || null)}
        className="instance-select"
      >
        <option value="">🌐 Todas as instâncias</option>
        
        {instances.map(instance => (
          <option key={instance.instance_id} value={instance.instance_id}>
            {instance.instance_id === 'default' 
              ? '🏠 Padrão' 
              : `🔧 ${instance.instance_id}`
            } ({instance.total_inspections} inspeções)
          </option>
        ))}
      </select>
      
      <div className="instance-info">
        {selectedInstance ? (
          <span className="current-instance">
            Exibindo dados de: <strong>{selectedInstance}</strong>
          </span>
        ) : (
          <span className="all-instances">
            Exibindo dados consolidados de todas as instâncias
          </span>
        )}
      </div>
    </div>
  );
};

export default InstanceSelector;