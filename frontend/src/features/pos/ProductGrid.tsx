import React, { useEffect, useState } from 'react';
import { isAxiosError } from 'axios';
import { toast } from 'sonner';
import api from '../../api/axiosInstance';
import { getApiErrorMessage } from '../../utils/apiError';
import { useAppDispatch } from '../../store/hooks';
import { addToCart } from '../../store/slices/cartSlice';
import { saveProductsLocally, getLocalProducts } from '../../utils/offlineDb';

// --- Interfaces ---
interface CatalogItem {
  id: number;
  name: string;
  sku: string;
  selling_price: string;
  category?: string;
  image?: string;
}

interface StockItem {
  id: number;
  total_quantity: number;
}

export interface Product extends CatalogItem {
  available_qty: number;
}

const ProductGrid: React.FC = () => {
  const dispatch = useAppDispatch();
  const [products, setProducts] = useState<Product[]>([]);
  const [searchTerm, setSearchTerm] = useState('');
  const [isLoading, setIsLoading] = useState(true);
  const [isOfflineMode, setIsOfflineMode] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  
  const branchId = localStorage.getItem('branchId');

  useEffect(() => {
    const loadData = async () => {
      setIsLoading(true);
      setError(null);

      if (!branchId) {
        setIsOfflineMode(false);
        setError(
          'No operating branch is selected. Start a shift and choose a branch before using the POS terminal.'
        );
        setIsLoading(false);
        return;
      }

      try {
        const [catalogRes, stockRes] = await Promise.all([
          api.get('/inventory/catalog/'),
          api.get(`/inventory/levels/${branchId}/`)
        ]);

        const catalogItems: CatalogItem[] = catalogRes.data;
        const stockItems: StockItem[] = stockRes.data;

        const mergedProducts: Product[] = catalogItems.map(catalogItem => {
          const matchingStock = stockItems.find(s => s.id === catalogItem.id);
          return {
            ...catalogItem,
            available_qty: matchingStock ? matchingStock.total_quantity : 0
          };
        });

        setProducts(mergedProducts);
        setIsOfflineMode(false);

        try {
            await saveProductsLocally(mergedProducts);
        } catch (dbErr: any) { 
            console.error("Failed to cache products to IndexedDB:", dbErr);
        }

      } catch (err: any) {
        const isNetworkFailure =
          !navigator.onLine ||
          (isAxiosError(err) && !err.response) ||
          err?.code === 'ERR_NETWORK' ||
          err?.code === 'ECONNABORTED';

        if (!isNetworkFailure) {
          // The server answered (401/403/404/500). Never pretend this is
          // "offline mode"; show the real problem so it can be fixed.
          const message = getApiErrorMessage(
            err,
            'We could not load the product catalog. Please try again.'
          );
          setError(message);
          toast.error(message);
          console.error("Failed to load POS catalog:", err);
          return;
        }

        console.error("Network request failed, falling back to local DB...", err);
        
        try {
            const localData = await getLocalProducts();
            if (localData && localData.length > 0) {
                setProducts(localData);
                setIsOfflineMode(true); 
            } else {
                setError(
                  'You are offline and no products are cached on this device yet.'
                );
            }
        } catch (fallbackErr: any) { 
            console.error("Failed to retrieve from local DB:", fallbackErr);
            setError('You are offline and cached products could not be loaded.');
        }

      } finally {
        setIsLoading(false);
      }
    };

    loadData();
  }, [branchId, reloadKey]);

  const filteredProducts = products.filter(p => 
    p.name.toLowerCase().includes(searchTerm.toLowerCase()) || 
    p.sku.toLowerCase().includes(searchTerm.toLowerCase())
  );

  return (
    <div className="flex-1 flex flex-col p-4 bg-gray-50 overflow-hidden relative">
      
      {/* OFFLINE MODE BANNER */}
      {isOfflineMode && (
          <div className="bg-orange-100 border-l-4 border-orange-500 text-orange-800 p-3 mb-4 rounded shadow-sm flex items-center justify-between animate-fade-in">
              <div className="flex items-center gap-2">
                  <span className="text-xl">⚠️</span>
                  <div>
                      <p className="font-bold text-sm">Offline Mode Active</p>
                      <p className="text-xs">You are disconnected. Browsing catalog from local storage.</p>
                  </div>
              </div>
          </div>
      )}

      {/* LOAD ERROR (not an offline/network failure) */}
      {error && !isOfflineMode && (
          <div className="bg-red-50 border-l-4 border-red-500 text-red-800 p-4 mb-4 rounded shadow-sm flex items-center justify-between gap-3">
              <div>
                  <p className="font-bold text-sm">Could not load products</p>
                  <p className="text-xs mt-1">{error}</p>
              </div>
              <button
                type="button"
                onClick={() => setReloadKey((k) => k + 1)}
                className="shrink-0 rounded-lg bg-red-600 px-3 py-2 text-xs font-bold text-white hover:bg-red-700"
              >
                Try Again
              </button>
          </div>
      )}

      {/* Search Bar */}
      <div className="mb-4">
        <input 
          type="text" 
          placeholder="Search products by name or SKU..." 
          value={searchTerm}
          onChange={(e) => setSearchTerm(e.target.value)}
          className="w-full p-3 pl-4 rounded-lg border border-gray-300 shadow-sm focus:ring-2 focus:ring-blue-500 outline-none transition-shadow font-medium"
        />
      </div>

      {/* Loading State */}
      {isLoading ? (
        <div className="flex-1 flex items-center justify-center text-gray-500">
           <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600 mr-3"></div>
           Syncing Catalog...
        </div>
      ) : (
        /* Product Grid */
        <div className="flex-1 overflow-y-auto pr-2 pb-20">
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-4">
            {filteredProducts.map(product => (
              <button 
                key={product.id}
                onClick={() => {
                  if (product.available_qty > 0) {
                      dispatch(addToCart({
                          id: product.id,
                          name: product.name,
                          price: Number(product.selling_price),
                          sku: product.sku
                      }));
                  }
                }}
                disabled={product.available_qty <= 0}
                className={`p-4 rounded-xl flex flex-col text-left transition-all duration-200 border ${
                  product.available_qty > 0 
                    ? 'bg-white border-gray-200 hover:border-blue-500 hover:shadow-md' 
                    : 'bg-gray-100 border-gray-200 opacity-60 cursor-not-allowed'
                }`}
              >
                {/* SKU and Quantity Row */}
                <div className="flex justify-between items-start w-full mb-2 gap-2">
                  <span className="text-xs font-bold text-gray-400 uppercase tracking-wider truncate">
                    {product.sku}
                  </span>
                  <span className={`shrink-0 text-xs px-2 py-0.5 rounded-full font-bold whitespace-nowrap ${product.available_qty > 0 ? 'bg-green-100 text-green-700' : 'bg-red-100 text-red-700'}`}>
                     {product.available_qty}
                  </span>
                </div>
                
                {/* Product Name with text wrapping and clamping */}
                <h3 className="font-bold text-gray-800 text-base md:text-lg leading-tight mb-4 break-words line-clamp-2 w-full">
                  {product.name}
                </h3>
                
                {/* Price and Category Row */}
                <div className="mt-auto flex justify-between items-end w-full gap-2">
                    <div className="text-lg md:text-xl font-bold text-blue-600 truncate">
                      ₦{Number(product.selling_price).toLocaleString()}
                    </div>
                    {product.category && (
                        <div className="text-[10px] text-gray-400 bg-gray-50 px-1.5 py-0.5 rounded truncate max-w-[40%]" title={product.category}>
                            {product.category}
                        </div>
                    )}
                </div>
              </button>
            ))}
          </div>
          
          {filteredProducts.length === 0 && !isLoading && (
            <div className="text-center text-gray-500 mt-10 p-8 bg-white rounded-xl border border-dashed border-gray-300">
                No products found matching "{searchTerm}"
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default ProductGrid;