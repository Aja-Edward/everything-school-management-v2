import React, { createContext, useContext, ReactNode, useEffect } from 'react';
import { useAuthLost } from '@/hooks/useAuthLost';
import AuthLostModal from './AuthLostModal';
import { useSchoolBrand } from '@/hooks/useSchoolBrand';
import { readSchoolBrand } from '@/utils/schoolBrand';

interface AuthLostContextType {
  showAuthLost: (message?: string) => void;
  hideAuthLost: () => void;
  handleAuthLost: (message?: string) => void;
}

const AuthLostContext = createContext<AuthLostContextType | undefined>(undefined);

export const useAuthLostContext = () => {
  const context = useContext(AuthLostContext);
  if (!context) {
    throw new Error('useAuthLostContext must be used within an AuthLostProvider');
  }
  return context;
};

interface AuthLostProviderProps {
  children: ReactNode;
}

export const AuthLostProvider: React.FC<AuthLostProviderProps> = ({ children }) => {

  const { isAuthLost, authLostMessage, showAuthLost, hideAuthLost, handleAuthLost } = useAuthLost();

  // Not from the settings alone: they need a login, which is just what is
  // missing when this popup shows.
  const currentBrand = useSchoolBrand();
  const brand = currentBrand ?? readSchoolBrand();

  useEffect(() => {
    const onSessionTimeout = (e: CustomEvent) => {
      handleAuthLost(e.detail?.message);
    };
    window.addEventListener('session:timeout' as any, onSessionTimeout);
    return () => window.removeEventListener('session:timeout' as any, onSessionTimeout);
  }, [handleAuthLost]);

  const contextValue: AuthLostContextType = {
    showAuthLost,
    hideAuthLost,
    handleAuthLost,
  };

  return (
    <AuthLostContext.Provider value={contextValue}>
      {children}
      <AuthLostModal 
        isOpen={isAuthLost} 
        onClose={hideAuthLost}
        message={authLostMessage}
        logoUrl={brand?.logo || undefined}
        schoolName={brand?.name}
        primaryColor={brand?.color || undefined}
      />
    </AuthLostContext.Provider>
  );
};














